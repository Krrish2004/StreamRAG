//! C++ source code parser using `libclang` via the `clang` crate.
//!
//! Extracts code entities from C++ source files: all C entities plus
//! classes, methods, constructors, destructors, namespaces, templates,
//! and using declarations, returning them as msgpack-compatible
//! `rmpv::Value` maps.

use std::collections::HashSet;
use std::sync::LazyLock;

use rmpv::Value;

use crate::c_parser::CLANG_MUTEX;
use sha2::{Digest, Sha256};

// ---------------------------------------------------------------------------
// Builtin filter sets (matching Python's CPP_BUILTINS and CPP_COMMON_METHODS)
// ---------------------------------------------------------------------------

static CPP_BUILTINS: LazyLock<HashSet<&'static str>> = LazyLock::new(|| {
    [
        // C++ specific
        "std", "cout", "cin", "cerr", "clog", "endl",
        // C I/O
        "printf", "scanf", "fprintf", "fscanf", "sprintf", "snprintf",
        "puts", "gets", "getchar", "putchar",
        // Memory
        "malloc", "calloc", "realloc", "free", "new", "delete",
        // Operators
        "sizeof", "alignof", "offsetof",
        // String
        "string", "wstring", "to_string", "stoi", "stol", "stof", "stod",
        "strlen", "strcpy", "strncpy", "strcat", "strncat",
        "strcmp", "strncmp", "memcpy", "memmove", "memset", "memcmp",
        // Containers
        "vector", "map", "unordered_map", "set", "unordered_set",
        "list", "deque", "queue", "stack", "priority_queue", "array",
        // Utility
        "pair", "tuple", "optional", "variant", "any",
        // Smart pointers
        "shared_ptr", "unique_ptr", "weak_ptr", "make_shared", "make_unique",
        // Move semantics
        "move", "forward", "swap", "exchange",
        // Algorithms
        "min", "max", "abs", "sort", "find", "count", "begin", "end",
        "size", "empty",
        // Casts
        "static_cast", "dynamic_cast", "const_cast", "reinterpret_cast",
        // Primitive types
        "int", "long", "short", "char", "float", "double", "bool", "void",
        "unsigned", "signed", "size_t", "ptrdiff_t",
        "nullptr", "NULL",
        "int8_t", "int16_t", "int32_t", "int64_t",
        "uint8_t", "uint16_t", "uint32_t", "uint64_t",
        // Keywords
        "auto", "decltype", "constexpr",
        "assert", "static_assert",
        "this", "true", "false",
        "class", "struct", "enum",
        "public", "private", "protected",
        "virtual", "override", "final",
        "const", "volatile", "mutable",
        "inline", "explicit",
        "namespace", "using", "typedef", "template", "typename",
        // Exception handling
        "try", "catch", "throw", "noexcept",
        "exception", "runtime_error", "logic_error",
        "invalid_argument", "out_of_range", "overflow_error", "underflow_error",
        // Concurrency
        "thread", "mutex", "lock_guard", "unique_lock",
        "condition_variable", "atomic", "future", "promise", "async",
        // Functional
        "function", "bind", "ref", "cref",
        // Algorithms
        "for_each", "transform", "accumulate", "reduce",
    ]
    .iter()
    .copied()
    .collect()
});

static CPP_COMMON_METHODS: LazyLock<HashSet<&'static str>> = LazyLock::new(|| {
    [
        // Container methods
        "push_back", "pop_back", "emplace_back", "emplace",
        "insert", "erase", "clear", "resize", "reserve",
        "front", "back", "at", "data",
        "begin", "end", "cbegin", "cend", "rbegin", "rend",
        "size", "empty", "capacity", "max_size",
        "find", "count", "contains", "lower_bound", "upper_bound",
        "first", "second", "get",
        // Stack/queue
        "push", "pop", "top",
        // I/O
        "open", "close", "read", "write", "flush",
        "seekg", "seekp", "str", "c_str",
        // String
        "substr", "append", "replace", "compare", "length",
        "rfind", "find_first_of", "find_last_of",
        // Concurrency
        "lock", "unlock", "try_lock",
        "wait", "notify_one", "notify_all",
        "load", "store", "exchange", "compare_exchange_strong",
        // Smart pointer
        "reset", "release", "swap",
        // Exception
        "what", "code", "message",
    ]
    .iter()
    .copied()
    .collect()
});

// ---------------------------------------------------------------------------
// Hash utilities
// ---------------------------------------------------------------------------

fn sha256_short(text: &str) -> String {
    let mut hasher = Sha256::new();
    hasher.update(text.as_bytes());
    let result = hasher.finalize();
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
// Builtin filtering
// ---------------------------------------------------------------------------

fn is_builtin(name: &str, builtins: &HashSet<&str>, common_methods: &HashSet<&str>) -> bool {
    if builtins.contains(name) || common_methods.contains(name) {
        return true;
    }
    // Check the last segment of dotted names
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
    // Check the last segment of C++ scoped names (::)
    if let Some(sep_idx) = name.rfind("::") {
        let bare = &name[sep_idx + 2..];
        if common_methods.contains(bare) || builtins.contains(bare) {
            return true;
        }
    }
    false
}

// ---------------------------------------------------------------------------
// Source text extraction
// ---------------------------------------------------------------------------

fn source_text_by_lines(source: &str, line_start: usize, line_end: usize) -> String {
    let lines: Vec<&str> = source.lines().collect();
    if line_start == 0 || line_end == 0 || line_start > lines.len() {
        return String::new();
    }
    let start = line_start - 1;
    let end = line_end.min(lines.len());
    lines[start..end].join("\n")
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
        .map(|(module, item)| Value::Array(vec![Value::from(module), Value::from(item)]))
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
// Line number helpers
// ---------------------------------------------------------------------------

fn get_entity_lines(entity: &clang::Entity<'_>) -> Option<(u32, u32)> {
    let range = entity.get_range()?;
    let start = range.get_start().get_file_location();
    let end = range.get_end().get_file_location();
    Some((start.line, end.line))
}

// ---------------------------------------------------------------------------
// Call extraction
// ---------------------------------------------------------------------------

fn extract_calls(
    entity: &clang::Entity<'_>,
    calls: &mut Vec<String>,
    seen: &mut HashSet<String>,
    builtins: &HashSet<&str>,
    common_methods: &HashSet<&str>,
) {
    for child in entity.get_children() {
        match child.get_kind() {
            clang::EntityKind::CallExpr => {
                // Try get_name() first, then look at the first child (DeclRefExpr)
                let name = child.get_name().filter(|n| !n.is_empty()).or_else(|| {
                    // For unresolved calls, look at display_name
                    child.get_display_name().and_then(|dn| {
                        // Display name may include args like "init(int)"
                        let paren = dn.find('(');
                        let base = paren.map_or(dn.as_str(), |i| &dn[..i]);
                        if base.is_empty() {
                            None
                        } else {
                            Some(base.to_string())
                        }
                    })
                }).or_else(|| {
                    // Look at DeclRefExpr or OverloadedDeclRef children
                    child.get_children().iter().find_map(|c| {
                        match c.get_kind() {
                            clang::EntityKind::DeclRefExpr
                            | clang::EntityKind::OverloadedDeclRef
                            | clang::EntityKind::UnexposedExpr => {
                                c.get_name().filter(|n| !n.is_empty())
                            }
                            _ => None,
                        }
                    })
                });

                if let Some(name) = name {
                    if !is_builtin(&name, builtins, common_methods)
                        && seen.insert(name.clone())
                    {
                        calls.push(name);
                    }
                }
                extract_calls(&child, calls, seen, builtins, common_methods);
            }
            _ => {
                extract_calls(&child, calls, seen, builtins, common_methods);
            }
        }
    }
}

// ---------------------------------------------------------------------------
// Type reference extraction
// ---------------------------------------------------------------------------

fn extract_type_refs_from_entity(
    entity: &clang::Entity<'_>,
    type_refs: &mut Vec<String>,
    seen: &mut HashSet<String>,
    builtins: &HashSet<&str>,
) {
    for child in entity.get_children() {
        match child.get_kind() {
            clang::EntityKind::TypeRef | clang::EntityKind::TemplateRef => {
                if let Some(name) = child.get_name() {
                    if !name.is_empty()
                        && !builtins.contains(name.as_str())
                        && seen.insert(name.clone())
                    {
                        type_refs.push(name);
                    }
                }
            }
            clang::EntityKind::ParmDecl => {
                extract_type_refs_from_entity(&child, type_refs, seen, builtins);
            }
            _ => {}
        }
    }
}

// ---------------------------------------------------------------------------
// Parameter extraction
// ---------------------------------------------------------------------------

fn extract_params(entity: &clang::Entity<'_>) -> Vec<String> {
    match entity.get_arguments() {
        Some(args) => args
            .iter()
            .filter_map(|arg| arg.get_name())
            .filter(|n| !n.is_empty())
            .collect(),
        None => vec![],
    }
}

// ---------------------------------------------------------------------------
// Base class extraction (for C++ classes/structs)
// ---------------------------------------------------------------------------

fn extract_base_classes(
    entity: &clang::Entity<'_>,
    builtins: &HashSet<&str>,
) -> Vec<String> {
    let mut bases = Vec::new();
    for child in entity.get_children() {
        if child.get_kind() == clang::EntityKind::BaseSpecifier {
            if let Some(name) = child.get_name() {
                // The name from BaseSpecifier often includes "class Foo" or "struct Bar"
                // Extract just the type name
                let clean_name = name
                    .strip_prefix("class ")
                    .or_else(|| name.strip_prefix("struct "))
                    .unwrap_or(&name)
                    .to_string();
                if !clean_name.is_empty() && !builtins.contains(clean_name.as_str()) {
                    bases.push(clean_name);
                }
            }
        }
    }
    bases
}

// ---------------------------------------------------------------------------
// Include extraction from source text
// ---------------------------------------------------------------------------

fn extract_includes_from_source(source: &str) -> Vec<Value> {
    let mut entities = Vec::new();
    for (line_num_0, line) in source.lines().enumerate() {
        let trimmed = line.trim();
        if let Some(rest) = trimmed.strip_prefix("#include") {
            let rest = rest.trim();
            let header = if let Some(inner) = rest.strip_prefix('"') {
                inner.find('"').map(|end| inner[..end].to_string())
            } else if let Some(inner) = rest.strip_prefix('<') {
                inner.find('>').map(|end| inner[..end].to_string())
            } else {
                None
            };

            if let Some(header) = header {
                let line_num = line_num_0 + 1;
                let src_text = line.to_string();
                let import_name = header
                    .rsplit('/')
                    .next()
                    .unwrap_or(&header)
                    .to_string();

                entities.push(make_entity(
                    "import",
                    &import_name,
                    line_num,
                    line_num,
                    &src_text,
                    vec![],
                    vec![],
                    vec![],
                    vec![],
                    vec![(header, String::new())],
                    vec![],
                ));
            }
        }
    }
    entities
}

// ---------------------------------------------------------------------------
// Macro extraction from source text
// ---------------------------------------------------------------------------

fn extract_macros_from_source(
    source: &str,
    builtins: &HashSet<&str>,
    common_methods: &HashSet<&str>,
) -> Vec<Value> {
    let mut entities = Vec::new();
    let lines: Vec<&str> = source.lines().collect();
    let mut i = 0;
    while i < lines.len() {
        let trimmed = lines[i].trim();
        if let Some(rest) = trimmed.strip_prefix("#define") {
            let rest = rest.trim();
            if rest.is_empty() {
                i += 1;
                continue;
            }

            let (macro_name, has_args) = if let Some(paren_idx) = rest.find('(') {
                let name_part = &rest[..paren_idx];
                if name_part
                    .chars()
                    .all(|c| c.is_alphanumeric() || c == '_')
                    && !name_part.is_empty()
                {
                    (name_part.to_string(), true)
                } else {
                    let name_end = rest
                        .find(|c: char| !c.is_alphanumeric() && c != '_')
                        .unwrap_or(rest.len());
                    (rest[..name_end].to_string(), false)
                }
            } else {
                let name_end = rest
                    .find(|c: char| !c.is_alphanumeric() && c != '_')
                    .unwrap_or(rest.len());
                (rest[..name_end].to_string(), false)
            };

            if macro_name.is_empty() || is_builtin(&macro_name, builtins, common_methods) {
                i += 1;
                continue;
            }

            let line_start = i + 1;
            let mut line_end = line_start;
            let mut j = i;
            while j < lines.len() && lines[j].trim_end().ends_with('\\') {
                j += 1;
                line_end = j + 1;
            }

            let src_text = source_text_by_lines(source, line_start, line_end);
            let entity_type = if has_args { "function" } else { "variable" };

            entities.push(make_entity(
                entity_type,
                &macro_name,
                line_start,
                line_end,
                &src_text,
                vec![],
                vec![],
                vec![],
                vec![],
                vec![],
                vec![],
            ));

            i = j + 1;
        } else {
            i += 1;
        }
    }
    entities
}

// ---------------------------------------------------------------------------
// Scope name helpers
// ---------------------------------------------------------------------------

fn scoped_name(name: &str, scope: &[String]) -> String {
    if scope.is_empty() {
        name.to_string()
    } else {
        format!("{}.{}", scope.join("."), name)
    }
}

// ---------------------------------------------------------------------------
// AST walking for C++
// ---------------------------------------------------------------------------

fn process_cpp_entity(
    entity: &clang::Entity<'_>,
    source: &str,
    scope: &[String],
    builtins: &HashSet<&str>,
    common_methods: &HashSet<&str>,
    entities: &mut Vec<Value>,
) {
    // Only process entities from the main file
    if let Some(loc) = entity.get_location() {
        if !loc.is_in_main_file() {
            return;
        }
    }

    match entity.get_kind() {
        clang::EntityKind::FunctionDecl | clang::EntityKind::FunctionTemplate => {
            let name = match entity.get_name() {
                Some(n) if !n.is_empty() => n,
                _ => return,
            };

            let (line_start, line_end) = match get_entity_lines(entity) {
                Some(lines) => (lines.0 as usize, lines.1 as usize),
                None => return,
            };

            let scoped = scoped_name(&name, scope);
            let src_text = source_text_by_lines(source, line_start, line_end);
            let params = extract_params(entity);

            let mut calls = Vec::new();
            let mut call_seen = HashSet::new();
            extract_calls(entity, &mut calls, &mut call_seen, builtins, common_methods);

            let mut type_refs = Vec::new();
            let mut type_seen = HashSet::new();
            extract_type_refs_from_entity(entity, &mut type_refs, &mut type_seen, builtins);

            entities.push(make_entity(
                "function",
                &scoped,
                line_start,
                line_end,
                &src_text,
                calls,
                vec![],
                type_refs,
                vec![],
                vec![],
                params,
            ));
        }

        clang::EntityKind::ClassDecl | clang::EntityKind::ClassTemplate => {
            let name = match entity.get_name() {
                Some(n) if !n.is_empty() => n,
                _ => return,
            };

            // Skip forward declarations (no children that define the body)
            let has_body = entity.get_children().iter().any(|c| {
                matches!(
                    c.get_kind(),
                    clang::EntityKind::FieldDecl
                        | clang::EntityKind::Method
                        | clang::EntityKind::Constructor
                        | clang::EntityKind::Destructor
                        | clang::EntityKind::AccessSpecifier
                        | clang::EntityKind::BaseSpecifier
                )
            });
            // Accept classes even without body members (could be empty class)
            let (line_start, line_end) = match get_entity_lines(entity) {
                Some(lines) => (lines.0 as usize, lines.1 as usize),
                None => return,
            };
            // If start == end and no body, it's likely a forward declaration - skip
            if line_start == line_end && !has_body {
                return;
            }

            let scoped = scoped_name(&name, scope);
            let src_text = source_text_by_lines(source, line_start, line_end);
            let inherits = extract_base_classes(entity, builtins);

            let mut type_refs = Vec::new();
            let mut type_seen = HashSet::new();
            extract_type_refs_from_entity(entity, &mut type_refs, &mut type_seen, builtins);

            entities.push(make_entity(
                "class",
                &scoped,
                line_start,
                line_end,
                &src_text,
                vec![],
                inherits,
                type_refs,
                vec![],
                vec![],
                vec![],
            ));

            // Recurse into class members with updated scope
            let mut class_scope = scope.to_vec();
            class_scope.push(name);
            for child in entity.get_children() {
                process_cpp_entity(&child, source, &class_scope, builtins, common_methods, entities);
            }
            return; // Don't recurse again below
        }

        clang::EntityKind::StructDecl => {
            let name = match entity.get_name() {
                Some(n) if !n.is_empty() => n,
                _ => return,
            };

            let (line_start, line_end) = match get_entity_lines(entity) {
                Some(lines) => (lines.0 as usize, lines.1 as usize),
                None => return,
            };

            // Skip forward declarations
            if line_start == line_end
                && !entity.get_children().iter().any(|c| {
                    matches!(
                        c.get_kind(),
                        clang::EntityKind::FieldDecl
                            | clang::EntityKind::Method
                            | clang::EntityKind::AccessSpecifier
                    )
                })
            {
                return;
            }

            let scoped = scoped_name(&name, scope);
            let src_text = source_text_by_lines(source, line_start, line_end);
            let inherits = extract_base_classes(entity, builtins);

            let mut type_refs = Vec::new();
            let mut type_seen = HashSet::new();
            extract_type_refs_from_entity(entity, &mut type_refs, &mut type_seen, builtins);

            entities.push(make_entity(
                "class",
                &scoped,
                line_start,
                line_end,
                &src_text,
                vec![],
                inherits,
                type_refs,
                vec![],
                vec![],
                vec![],
            ));

            // Recurse into struct members with updated scope
            let mut struct_scope = scope.to_vec();
            struct_scope.push(name);
            for child in entity.get_children() {
                process_cpp_entity(
                    &child,
                    source,
                    &struct_scope,
                    builtins,
                    common_methods,
                    entities,
                );
            }
            return;
        }

        clang::EntityKind::EnumDecl | clang::EntityKind::UnionDecl => {
            let name = match entity.get_name() {
                Some(n) if !n.is_empty() => n,
                _ => return,
            };

            let (line_start, line_end) = match get_entity_lines(entity) {
                Some(lines) => (lines.0 as usize, lines.1 as usize),
                None => return,
            };

            let scoped = scoped_name(&name, scope);
            let src_text = source_text_by_lines(source, line_start, line_end);

            entities.push(make_entity(
                "class",
                &scoped,
                line_start,
                line_end,
                &src_text,
                vec![],
                vec![],
                vec![],
                vec![],
                vec![],
                vec![],
            ));
        }

        clang::EntityKind::Method => {
            let name = match entity.get_name() {
                Some(n) if !n.is_empty() => n,
                _ => return,
            };

            let (line_start, line_end) = match get_entity_lines(entity) {
                Some(lines) => (lines.0 as usize, lines.1 as usize),
                None => return,
            };

            let scoped = scoped_name(&name, scope);
            let src_text = source_text_by_lines(source, line_start, line_end);
            let params = extract_params(entity);

            let mut calls = Vec::new();
            let mut call_seen = HashSet::new();
            extract_calls(entity, &mut calls, &mut call_seen, builtins, common_methods);

            let mut type_refs = Vec::new();
            let mut type_seen = HashSet::new();
            extract_type_refs_from_entity(entity, &mut type_refs, &mut type_seen, builtins);

            entities.push(make_entity(
                "function",
                &scoped,
                line_start,
                line_end,
                &src_text,
                calls,
                vec![],
                type_refs,
                vec![],
                vec![],
                params,
            ));
        }

        clang::EntityKind::Constructor | clang::EntityKind::Destructor => {
            let name = match entity.get_name() {
                Some(n) if !n.is_empty() => n,
                _ => return,
            };

            let (line_start, line_end) = match get_entity_lines(entity) {
                Some(lines) => (lines.0 as usize, lines.1 as usize),
                None => return,
            };

            let scoped = scoped_name(&name, scope);
            let src_text = source_text_by_lines(source, line_start, line_end);
            let params = extract_params(entity);

            let mut calls = Vec::new();
            let mut call_seen = HashSet::new();
            extract_calls(entity, &mut calls, &mut call_seen, builtins, common_methods);

            let mut type_refs = Vec::new();
            let mut type_seen = HashSet::new();
            extract_type_refs_from_entity(entity, &mut type_refs, &mut type_seen, builtins);

            entities.push(make_entity(
                "function",
                &scoped,
                line_start,
                line_end,
                &src_text,
                calls,
                vec![],
                type_refs,
                vec![],
                vec![],
                params,
            ));
        }

        clang::EntityKind::Namespace => {
            // Namespace is a scope container - don't emit as entity, just track scope
            let name = match entity.get_name() {
                Some(n) if !n.is_empty() => n,
                _ => {
                    // Anonymous namespace - recurse with same scope
                    for child in entity.get_children() {
                        process_cpp_entity(
                            &child, source, scope, builtins, common_methods, entities,
                        );
                    }
                    return;
                }
            };

            let mut ns_scope = scope.to_vec();
            ns_scope.push(name);
            for child in entity.get_children() {
                process_cpp_entity(
                    &child,
                    source,
                    &ns_scope,
                    builtins,
                    common_methods,
                    entities,
                );
            }
            return; // Don't recurse again below
        }

        clang::EntityKind::TypedefDecl | clang::EntityKind::TypeAliasDecl => {
            let name = match entity.get_name() {
                Some(n) if !n.is_empty() => n,
                _ => return,
            };

            let (line_start, line_end) = match get_entity_lines(entity) {
                Some(lines) => (lines.0 as usize, lines.1 as usize),
                None => return,
            };

            let scoped = scoped_name(&name, scope);
            let src_text = source_text_by_lines(source, line_start, line_end);

            let mut type_refs = Vec::new();
            let mut type_seen = HashSet::new();
            extract_type_refs_from_entity(entity, &mut type_refs, &mut type_seen, builtins);

            entities.push(make_entity(
                "variable",
                &scoped,
                line_start,
                line_end,
                &src_text,
                vec![],
                vec![],
                type_refs,
                vec![],
                vec![],
                vec![],
            ));
        }

        clang::EntityKind::UsingDeclaration => {
            let name = match entity.get_name() {
                Some(n) if !n.is_empty() => n,
                _ => return,
            };

            let (line_start, line_end) = match get_entity_lines(entity) {
                Some(lines) => (lines.0 as usize, lines.1 as usize),
                None => return,
            };

            let scoped = scoped_name(&name, scope);
            let src_text = source_text_by_lines(source, line_start, line_end);

            entities.push(make_entity(
                "import",
                &scoped,
                line_start,
                line_end,
                &src_text,
                vec![],
                vec![],
                vec![],
                vec![],
                vec![(String::new(), name)],
                vec![],
            ));
        }

        _ => {}
    }

    // Recurse into children (for non-class/namespace entities)
    for child in entity.get_children() {
        process_cpp_entity(&child, source, scope, builtins, common_methods, entities);
    }
}

// ---------------------------------------------------------------------------
// Main parser entry point
// ---------------------------------------------------------------------------

/// Parse C++ source code and return a msgpack value with the extracted entities.
pub fn parse_cpp(source: &str, file_path: &str) -> Value {
    if source.trim().is_empty() {
        return Value::Map(vec![
            (Value::from("ok"), Value::from(true)),
            (Value::from("entities"), Value::Array(vec![])),
        ]);
    }

    let builtins = &*CPP_BUILTINS;
    let common_methods = &*CPP_COMMON_METHODS;

    // Extract includes and macros from source text (preprocessor entities)
    let mut entities = extract_includes_from_source(source);
    entities.extend(extract_macros_from_source(source, builtins, common_methods));

    // Serialize libclang access (Clang is a singleton)
    let _lock = CLANG_MUTEX.lock().unwrap_or_else(|e| e.into_inner());

    // Try to parse with libclang
    let clang = match clang::Clang::new() {
        Ok(c) => c,
        Err(_) => {
            return Value::Map(vec![
                (Value::from("ok"), Value::from(true)),
                (Value::from("entities"), Value::Array(entities)),
            ]);
        }
    };

    let index = clang::Index::new(&clang, false, false);

    let parse_name = if file_path.is_empty() {
        "temp.cpp"
    } else {
        file_path
    };

    let unsaved = clang::Unsaved::new(parse_name, source);
    let tu = match index
        .parser(parse_name)
        .unsaved(&[unsaved])
        .arguments(&["-std=c++17", "-xc++"])
        .parse()
    {
        Ok(tu) => tu,
        Err(e) => {
            return Value::Map(vec![
                (Value::from("ok"), Value::from(false)),
                (
                    Value::from("error"),
                    Value::from(format!("C++ parse error: {:?}", e)),
                ),
            ]);
        }
    };

    let root = tu.get_entity();
    let scope: Vec<String> = vec![];
    process_cpp_entity(&root, source, &scope, builtins, common_methods, &mut entities);

    Value::Map(vec![
        (Value::from("ok"), Value::from(true)),
        (
            Value::from("entities"),
            Value::Array(entities),
        ),
    ])
}

// ---------------------------------------------------------------------------
// Unit tests
// ---------------------------------------------------------------------------

#[cfg(test)]
mod tests {
    use super::*;

    fn parse_entities(source: &str) -> Vec<Value> {
        let result = parse_cpp(source, "test.cpp");
        let map = result.as_map().unwrap();
        let ok = map
            .iter()
            .find(|(k, _)| k.as_str() == Some("ok"))
            .unwrap()
            .1
            .as_bool()
            .unwrap();
        assert!(ok, "parse failed");
        map.iter()
            .find(|(k, _)| k.as_str() == Some("entities"))
            .unwrap()
            .1
            .as_array()
            .unwrap()
            .clone()
    }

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

    fn find_entity<'a>(entities: &'a [Value], name: &str) -> Option<&'a Value> {
        entities
            .iter()
            .find(|e| get_str_field(e, "name") == name)
    }

    // ── Empty source ─────────────────────────────────────────────────────

    #[test]
    fn test_empty_source() {
        let result = parse_cpp("", "test.cpp");
        let map = result.as_map().unwrap();
        let ok = map
            .iter()
            .find(|(k, _)| k.as_str() == Some("ok"))
            .unwrap()
            .1
            .as_bool()
            .unwrap();
        assert!(ok);
    }

    // ── Free function ────────────────────────────────────────────────────

    #[test]
    fn test_free_function() {
        let source = "int add(int a, int b) {\n    return a + b;\n}\n";
        let entities = parse_entities(source);
        let func = find_entity(&entities, "add");
        assert!(func.is_some(), "should find 'add'");
        assert_eq!(get_str_field(func.unwrap(), "entity_type"), "function");
        let params = get_str_array(func.unwrap(), "params");
        assert!(params.contains(&"a".to_string()));
        assert!(params.contains(&"b".to_string()));
    }

    // ── Class extraction ─────────────────────────────────────────────────

    #[test]
    fn test_class() {
        let source = r#"class Shape {
public:
    virtual double area() const = 0;
};
"#;
        let entities = parse_entities(source);
        let cls = find_entity(&entities, "Shape");
        assert!(cls.is_some(), "should find class 'Shape'");
        assert_eq!(get_str_field(cls.unwrap(), "entity_type"), "class");
    }

    #[test]
    fn test_class_with_inheritance() {
        let source = r#"class Base {
public:
    virtual void foo() {}
};

class Derived : public Base {
public:
    void foo() override {}
};
"#;
        let entities = parse_entities(source);
        let derived = find_entity(&entities, "Derived");
        assert!(derived.is_some(), "should find class 'Derived'");
        let inherits = get_str_array(derived.unwrap(), "inherits");
        assert!(
            inherits.contains(&"Base".to_string()),
            "Derived should inherit from Base, got: {:?}",
            inherits
        );
    }

    // ── Method extraction ────────────────────────────────────────────────

    #[test]
    fn test_class_methods() {
        let source = r#"class Calculator {
public:
    int compute(int x) {
        return helper(x);
    }
private:
    int helper(int x) {
        return x * 2;
    }
};
"#;
        let entities = parse_entities(source);

        // Check class
        let cls = find_entity(&entities, "Calculator");
        assert!(cls.is_some(), "should find 'Calculator'");

        // Check scoped methods
        let compute = find_entity(&entities, "Calculator.compute");
        assert!(compute.is_some(), "should find 'Calculator.compute'");
        assert_eq!(
            get_str_field(compute.unwrap(), "entity_type"),
            "function"
        );

        let helper = find_entity(&entities, "Calculator.helper");
        assert!(helper.is_some(), "should find 'Calculator.helper'");

        // Check calls
        let calls = get_str_array(compute.unwrap(), "calls");
        assert!(
            calls.contains(&"helper".to_string()),
            "compute should call helper, got: {:?}",
            calls
        );
    }

    // ── Constructor / Destructor ─────────────────────────────────────────

    #[test]
    fn test_constructor_destructor() {
        let source = r#"void init(int);
void cleanup();

class Resource {
public:
    Resource(int size) {
        init(size);
    }
    ~Resource() {
        cleanup();
    }
};
"#;
        let entities = parse_entities(source);

        let ctor = find_entity(&entities, "Resource.Resource");
        assert!(ctor.is_some(), "should find constructor 'Resource.Resource'");
        assert_eq!(get_str_field(ctor.unwrap(), "entity_type"), "function");
        let ctor_calls = get_str_array(ctor.unwrap(), "calls");
        assert!(
            ctor_calls.contains(&"init".to_string()),
            "constructor should call init, got: {:?}",
            ctor_calls
        );

        let dtor = find_entity(&entities, "Resource.~Resource");
        assert!(
            dtor.is_some(),
            "should find destructor 'Resource.~Resource'"
        );
        assert_eq!(get_str_field(dtor.unwrap(), "entity_type"), "function");
        let dtor_calls = get_str_array(dtor.unwrap(), "calls");
        assert!(
            dtor_calls.contains(&"cleanup".to_string()),
            "destructor should call cleanup, got: {:?}",
            dtor_calls
        );
    }

    // ── Namespace scoping ────────────────────────────────────────────────

    #[test]
    fn test_namespace() {
        let source = r#"namespace mylib {
    int helper() {
        return 42;
    }

    class Widget {
    public:
        void render() {}
    };
}
"#;
        let entities = parse_entities(source);

        let helper = find_entity(&entities, "mylib.helper");
        assert!(
            helper.is_some(),
            "should find 'mylib.helper', entities: {:?}",
            entities
                .iter()
                .map(|e| get_str_field(e, "name"))
                .collect::<Vec<_>>()
        );
        assert_eq!(
            get_str_field(helper.unwrap(), "entity_type"),
            "function"
        );

        let widget = find_entity(&entities, "mylib.Widget");
        assert!(widget.is_some(), "should find 'mylib.Widget'");
        assert_eq!(get_str_field(widget.unwrap(), "entity_type"), "class");

        let render = find_entity(&entities, "mylib.Widget.render");
        assert!(
            render.is_some(),
            "should find 'mylib.Widget.render'"
        );
    }

    // ── Enum extraction ──────────────────────────────────────────────────

    #[test]
    fn test_enum_class() {
        let source = r#"enum class Color {
    Red,
    Green,
    Blue
};
"#;
        let entities = parse_entities(source);
        let en = find_entity(&entities, "Color");
        assert!(en.is_some(), "should find enum 'Color'");
        assert_eq!(get_str_field(en.unwrap(), "entity_type"), "class");
    }

    // ── Using declaration ────────────────────────────────────────────────

    #[test]
    fn test_using_declaration() {
        // Note: using declarations need to reference something that exists.
        // For a standalone "using" to be parsed by clang, we need a namespace context.
        let source = r#"namespace outer {
    void foo() {}
}
namespace inner {
    using outer::foo;
}
"#;
        let entities = parse_entities(source);
        let using_entities: Vec<&Value> = entities
            .iter()
            .filter(|e| get_str_field(e, "entity_type") == "import")
            .filter(|e| {
                let name = get_str_field(e, "name");
                name.contains("foo") && !name.contains("#include")
            })
            .collect();
        // Should have a using declaration for foo
        assert!(
            !using_entities.is_empty(),
            "should find using declaration, all entities: {:?}",
            entities
                .iter()
                .map(|e| format!(
                    "{}:{}",
                    get_str_field(e, "entity_type"),
                    get_str_field(e, "name")
                ))
                .collect::<Vec<_>>()
        );

        // Verify import tuple format: ["", name]
        for ue in &using_entities {
            let imports = get_import_tuples(ue);
            assert!(
                imports.iter().any(|(module, _)| module.is_empty()),
                "using declaration import should have empty module"
            );
        }
    }

    // ── Include extraction ───────────────────────────────────────────────

    #[test]
    fn test_includes() {
        let source = r#"#include <iostream>
#include "myclass.h"
"#;
        let entities = parse_entities(source);
        let includes: Vec<&Value> = entities
            .iter()
            .filter(|e| get_str_field(e, "entity_type") == "import")
            .collect();
        assert!(includes.len() >= 2, "should find at least 2 includes");

        let iostream = includes
            .iter()
            .find(|e| get_str_field(e, "name") == "iostream");
        assert!(iostream.is_some(), "should find iostream include");
        let imports = get_import_tuples(iostream.unwrap());
        assert_eq!(imports, vec![("iostream".to_string(), String::new())]);
    }

    // ── Macro extraction ─────────────────────────────────────────────────

    #[test]
    fn test_macro() {
        let source = "#define PI 3.14159\n#define SQUARE(x) ((x) * (x))\n";
        let entities = parse_entities(source);

        let pi = find_entity(&entities, "PI");
        assert!(pi.is_some(), "should find 'PI'");
        assert_eq!(get_str_field(pi.unwrap(), "entity_type"), "variable");

        let square = find_entity(&entities, "SQUARE");
        assert!(square.is_some(), "should find 'SQUARE'");
        assert_eq!(
            get_str_field(square.unwrap(), "entity_type"),
            "function"
        );
    }

    // ── Builtin filtering ────────────────────────────────────────────────

    #[test]
    fn test_builtin_filtering() {
        let source = r#"void custom_process();

void example() {
    custom_process();
}
"#;
        let entities = parse_entities(source);
        let func = find_entity(&entities, "example");
        assert!(func.is_some());
        let calls = get_str_array(func.unwrap(), "calls");
        assert!(
            calls.contains(&"custom_process".to_string()),
            "custom_process should remain, got: {:?}",
            calls
        );
    }

    // ── Hash computation ─────────────────────────────────────────────────

    #[test]
    fn test_hash_format() {
        let entities = parse_entities("int foo() { return 0; }\n");
        let func = find_entity(&entities, "foo");
        assert!(func.is_some());
        let sig_hash = get_str_field(func.unwrap(), "signature_hash");
        let struct_hash = get_str_field(func.unwrap(), "structure_hash");
        assert_eq!(sig_hash.len(), 12);
        assert_eq!(struct_hash.len(), 12);
        assert_ne!(sig_hash, struct_hash);
    }

    // ── Typedef / type alias ─────────────────────────────────────────────

    #[test]
    fn test_typedef() {
        let source = "typedef unsigned long size_type;\n";
        let entities = parse_entities(source);
        let td = find_entity(&entities, "size_type");
        assert!(td.is_some(), "should find typedef 'size_type'");
        assert_eq!(get_str_field(td.unwrap(), "entity_type"), "variable");
    }

    // ── Complex file ─────────────────────────────────────────────────────

    #[test]
    fn test_complex_cpp_file() {
        let source = r#"#include <string>

#define VERSION 2

namespace app {
    class Logger {
    public:
        Logger(int level) {}
        ~Logger() {}
        void log(const char* msg) {
            format_message(msg);
        }
    private:
        void format_message(const char* msg) {}
    };

    class Server : public Logger {
    public:
        Server() : Logger(0) {}
        void start() {
            initialize();
        }
    private:
        void initialize() {}
    };

    int run() {
        return 0;
    }
}
"#;
        let entities = parse_entities(source);
        let names: Vec<String> = entities
            .iter()
            .map(|e| get_str_field(e, "name"))
            .collect();

        // Check namespace scoping
        assert!(
            names.contains(&"app.Logger".to_string()),
            "should have app.Logger, got: {:?}",
            names
        );
        assert!(
            names.contains(&"app.Server".to_string()),
            "should have app.Server"
        );
        assert!(
            names.contains(&"app.run".to_string()),
            "should have app.run"
        );

        // Check method scoping
        assert!(
            names.contains(&"app.Logger.log".to_string()),
            "should have app.Logger.log"
        );

        // Check inheritance
        let server = find_entity(&entities, "app.Server");
        assert!(server.is_some());
        let inherits = get_str_array(server.unwrap(), "inherits");
        assert!(
            inherits.contains(&"Logger".to_string()),
            "Server should inherit from Logger, got: {:?}",
            inherits
        );
    }

    // ── Struct with methods ──────────────────────────────────────────────

    #[test]
    fn test_struct_with_methods() {
        let source = r#"struct Point {
    int x;
    int y;
    int sum() { return x + y; }
};
"#;
        let entities = parse_entities(source);

        let st = find_entity(&entities, "Point");
        assert!(st.is_some(), "should find struct 'Point'");
        assert_eq!(get_str_field(st.unwrap(), "entity_type"), "class");

        let sum = find_entity(&entities, "Point.sum");
        assert!(sum.is_some(), "should find 'Point.sum'");
        assert_eq!(get_str_field(sum.unwrap(), "entity_type"), "function");
    }
}
