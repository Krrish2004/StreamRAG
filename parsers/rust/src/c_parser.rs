//! C source code parser using `libclang` via the `clang` crate.
//!
//! Extracts code entities (functions, structs, enums, unions, typedefs,
//! macro definitions, #include directives) from C source files, returning
//! them as msgpack-compatible `rmpv::Value` maps.

use std::collections::HashSet;
use std::sync::{LazyLock, Mutex};

use rmpv::Value;

/// Global mutex to serialize libclang access. The `clang` crate's `Clang` type
/// is a singleton — only one instance can exist at a time. This mutex ensures
/// concurrent parse requests don't race on `Clang::new()`.
pub(crate) static CLANG_MUTEX: LazyLock<Mutex<()>> = LazyLock::new(|| Mutex::new(()));
use sha2::{Digest, Sha256};

// ---------------------------------------------------------------------------
// Builtin filter sets (matching Python's C_BUILTINS and C_COMMON_METHODS)
// ---------------------------------------------------------------------------

pub(crate) static C_BUILTINS: LazyLock<HashSet<&'static str>> = LazyLock::new(|| {
    [
        // I/O
        "printf", "scanf", "fprintf", "fscanf", "sprintf", "snprintf",
        "puts", "gets", "getchar", "putchar", "fgets", "fputs",
        "fopen", "fclose", "fread", "fwrite", "fseek", "ftell",
        "rewind", "fflush", "feof", "ferror", "clearerr", "perror",
        // Memory
        "malloc", "calloc", "realloc", "free",
        "memcpy", "memmove", "memset", "memcmp",
        // String
        "strlen", "strcpy", "strncpy", "strcat", "strncat",
        "strcmp", "strncmp", "strchr", "strrchr", "strstr", "strtok",
        // Conversion
        "atoi", "atol", "atof", "strtol", "strtoul", "strtod",
        // Operators / keywords
        "sizeof", "offsetof", "assert", "static_assert",
        // Math
        "abs", "labs", "div", "ldiv", "rand", "srand",
        "time", "clock", "difftime",
        // Process
        "exit", "abort", "atexit", "system", "getenv",
        // Search/sort
        "qsort", "bsearch",
        // Primitive types
        "int", "long", "short", "char", "float", "double",
        "void", "unsigned", "signed",
        "const", "volatile", "static", "extern",
        "struct", "union", "enum", "typedef",
        // Standard types
        "size_t", "ptrdiff_t", "NULL", "EOF",
        "int8_t", "int16_t", "int32_t", "int64_t",
        "uint8_t", "uint16_t", "uint32_t", "uint64_t",
        "bool", "true", "false",
        // Math functions
        "sin", "cos", "tan", "sqrt", "pow", "log", "exp",
        "floor", "ceil", "fabs", "fmod",
    ]
    .iter()
    .copied()
    .collect()
});

// C has no methods, so this is empty
pub(crate) static C_COMMON_METHODS: LazyLock<HashSet<&'static str>> = LazyLock::new(HashSet::new);

// ---------------------------------------------------------------------------
// Hash utilities (shared pattern with rust_parser)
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
    // Check the last segment of dotted names (e.g., "foo.bar" -> "bar")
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
                // Try get_name() first, then look at display_name or child DeclRefExpr
                let name = child.get_name().filter(|n| !n.is_empty()).or_else(|| {
                    child.get_display_name().and_then(|dn| {
                        let paren = dn.find('(');
                        let base = paren.map_or(dn.as_str(), |i| &dn[..i]);
                        if base.is_empty() {
                            None
                        } else {
                            Some(base.to_string())
                        }
                    })
                }).or_else(|| {
                    child.get_children().iter().find_map(|c| {
                        match c.get_kind() {
                            clang::EntityKind::DeclRefExpr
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
                // Recurse into call arguments for nested calls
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
            clang::EntityKind::TypeRef => {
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
                // Look for type refs in parameter declarations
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
// Include extraction from preprocessor entities
// ---------------------------------------------------------------------------

/// Extracts #include directives from the source text directly.
/// libclang's InclusionDirective entities require detailed preprocessing
/// which may not be available, so we parse includes from the source.
fn extract_includes_from_source(source: &str) -> Vec<Value> {
    let mut entities = Vec::new();
    for (line_num_0, line) in source.lines().enumerate() {
        let trimmed = line.trim();
        if let Some(rest) = trimmed.strip_prefix("#include") {
            let rest = rest.trim();
            let (header, _is_system) = if let Some(inner) = rest.strip_prefix('"') {
                // #include "header.h"
                if let Some(end) = inner.find('"') {
                    (inner[..end].to_string(), false)
                } else {
                    continue;
                }
            } else if let Some(inner) = rest.strip_prefix('<') {
                // #include <header.h>
                if let Some(end) = inner.find('>') {
                    (inner[..end].to_string(), false)
                } else {
                    continue;
                }
            } else {
                continue;
            };

            let line_num = line_num_0 + 1; // 1-indexed
            let src_text = line.to_string();

            // Import name: use the filename portion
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
    entities
}

// ---------------------------------------------------------------------------
// Macro extraction from source text
// ---------------------------------------------------------------------------

/// Extracts #define macros from source text.
/// libclang's MacroDefinition requires detailed preprocessing, so we
/// parse macros from the source directly.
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

            // Extract macro name (and check for arguments)
            let (macro_name, has_args) = if let Some(paren_idx) = rest.find('(') {
                let name_part = &rest[..paren_idx];
                // Only treat as function-like macro if there's no space before '('
                if name_part.chars().all(|c| c.is_alphanumeric() || c == '_') && !name_part.is_empty() {
                    (name_part.to_string(), true)
                } else {
                    // Space before ( means it's an object-like macro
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

            if macro_name.is_empty()
                || is_builtin(&macro_name, builtins, common_methods)
            {
                i += 1;
                continue;
            }

            // Determine the end line (handle multi-line macros with \)
            let line_start = i + 1; // 1-indexed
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
// AST walking
// ---------------------------------------------------------------------------

fn process_c_entity(
    entity: &clang::Entity<'_>,
    source: &str,
    _scope: &[String],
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
        clang::EntityKind::FunctionDecl => {
            // Skip declarations without bodies (forward declarations)
            let has_body = entity
                .get_children()
                .iter()
                .any(|c| c.get_kind() == clang::EntityKind::CompoundStmt);
            if !has_body {
                // Still emit if it's a definition (has a body elsewhere won't apply for
                // unsaved files) - for forward declarations, skip
                if entity.get_definition().is_some()
                    && entity.get_definition().unwrap().get_location() != entity.get_location()
                {
                    return;
                }
                // It's a standalone declaration - still emit it
            }

            let name = match entity.get_name() {
                Some(n) if !n.is_empty() => n,
                _ => return,
            };

            let (line_start, line_end) = match get_entity_lines(entity) {
                Some(lines) => (lines.0 as usize, lines.1 as usize),
                None => return,
            };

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
                &name,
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

        clang::EntityKind::StructDecl
        | clang::EntityKind::EnumDecl
        | clang::EntityKind::UnionDecl => {
            let name = match entity.get_name() {
                Some(n) if !n.is_empty() => n,
                _ => return, // Skip anonymous structs/enums/unions
            };

            let (line_start, line_end) = match get_entity_lines(entity) {
                Some(lines) => (lines.0 as usize, lines.1 as usize),
                None => return,
            };

            let src_text = source_text_by_lines(source, line_start, line_end);

            let mut type_refs = Vec::new();
            let mut type_seen = HashSet::new();
            extract_type_refs_from_entity(entity, &mut type_refs, &mut type_seen, builtins);

            entities.push(make_entity(
                "class",
                &name,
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

        clang::EntityKind::TypedefDecl => {
            let name = match entity.get_name() {
                Some(n) if !n.is_empty() => n,
                _ => return,
            };

            let (line_start, line_end) = match get_entity_lines(entity) {
                Some(lines) => (lines.0 as usize, lines.1 as usize),
                None => return,
            };

            let src_text = source_text_by_lines(source, line_start, line_end);

            let mut type_refs = Vec::new();
            let mut type_seen = HashSet::new();
            extract_type_refs_from_entity(entity, &mut type_refs, &mut type_seen, builtins);

            entities.push(make_entity(
                "variable",
                &name,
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

        _ => {}
    }

    // Recurse into children
    for child in entity.get_children() {
        process_c_entity(&child, source, _scope, builtins, common_methods, entities);
    }
}

// ---------------------------------------------------------------------------
// Main parser entry point
// ---------------------------------------------------------------------------

/// Parse C source code and return a msgpack value with the extracted entities.
pub fn parse_c(source: &str, file_path: &str) -> Value {
    if source.trim().is_empty() {
        return Value::Map(vec![
            (Value::from("ok"), Value::from(true)),
            (Value::from("entities"), Value::Array(vec![])),
        ]);
    }

    let builtins = &*C_BUILTINS;
    let common_methods = &*C_COMMON_METHODS;

    // Extract includes and macros from source text (preprocessor entities)
    let mut entities = extract_includes_from_source(source);
    entities.extend(extract_macros_from_source(source, builtins, common_methods));

    // Serialize libclang access (Clang is a singleton)
    let _lock = CLANG_MUTEX.lock().unwrap_or_else(|e| e.into_inner());

    // Try to parse with libclang
    let clang = match clang::Clang::new() {
        Ok(c) => c,
        Err(_) => {
            // If libclang is not available, return what we have from text parsing
            return Value::Map(vec![
                (Value::from("ok"), Value::from(true)),
                (Value::from("entities"), Value::Array(entities)),
            ]);
        }
    };

    let index = clang::Index::new(&clang, false, false);

    // Use the provided file_path or default to "temp.c"
    let parse_name = if file_path.is_empty() {
        "temp.c"
    } else {
        file_path
    };

    let unsaved = clang::Unsaved::new(parse_name, source);
    let tu = match index
        .parser(parse_name)
        .unsaved(&[unsaved])
        .parse()
    {
        Ok(tu) => tu,
        Err(e) => {
            return Value::Map(vec![
                (Value::from("ok"), Value::from(false)),
                (
                    Value::from("error"),
                    Value::from(format!("C parse error: {:?}", e)),
                ),
            ]);
        }
    };

    let root = tu.get_entity();
    let scope: Vec<String> = vec![];
    process_c_entity(&root, source, &scope, builtins, common_methods, &mut entities);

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

    /// Helper: parse source and return the entities array
    fn parse_entities(source: &str) -> Vec<Value> {
        let result = parse_c(source, "test.c");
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
        let result = parse_c("", "test.c");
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

    // ── Function extraction ──────────────────────────────────────────────

    #[test]
    fn test_simple_function() {
        let source = "int add(int a, int b) {\n    return a + b;\n}\n";
        let entities = parse_entities(source);

        let func = find_entity(&entities, "add");
        assert!(func.is_some(), "should find function 'add'");
        let func = func.unwrap();
        assert_eq!(get_str_field(func, "entity_type"), "function");
        let params = get_str_array(func, "params");
        assert!(params.contains(&"a".to_string()));
        assert!(params.contains(&"b".to_string()));
    }

    #[test]
    fn test_function_with_calls() {
        let source = r#"void process(int* data) {
    int result = compute_hash(data);
    validate(result);
}
"#;
        let entities = parse_entities(source);
        let func = find_entity(&entities, "process");
        assert!(func.is_some(), "should find function 'process'");
        let calls = get_str_array(func.unwrap(), "calls");
        assert!(
            calls.contains(&"compute_hash".to_string()),
            "should contain compute_hash, got: {:?}",
            calls
        );
        assert!(
            calls.contains(&"validate".to_string()),
            "should contain validate, got: {:?}",
            calls
        );
    }

    #[test]
    fn test_function_builtin_filtering() {
        let source = r#"void example() {
    printf("hello\n");
    int* p = malloc(sizeof(int));
    free(p);
    custom_func();
}
"#;
        let entities = parse_entities(source);
        let func = find_entity(&entities, "example");
        assert!(func.is_some(), "should find function 'example'");
        let calls = get_str_array(func.unwrap(), "calls");
        assert!(
            !calls.contains(&"printf".to_string()),
            "printf should be filtered"
        );
        assert!(
            !calls.contains(&"malloc".to_string()),
            "malloc should be filtered"
        );
        assert!(
            !calls.contains(&"free".to_string()),
            "free should be filtered"
        );
        assert!(
            calls.contains(&"custom_func".to_string()),
            "custom_func should remain, got: {:?}",
            calls
        );
    }

    // ── Struct extraction ────────────────────────────────────────────────

    #[test]
    fn test_struct() {
        let source = r#"struct Point {
    int x;
    int y;
};
"#;
        let entities = parse_entities(source);
        let st = find_entity(&entities, "Point");
        assert!(st.is_some(), "should find struct 'Point'");
        assert_eq!(get_str_field(st.unwrap(), "entity_type"), "class");
    }

    // ── Enum extraction ──────────────────────────────────────────────────

    #[test]
    fn test_enum() {
        let source = r#"enum Color {
    RED,
    GREEN,
    BLUE
};
"#;
        let entities = parse_entities(source);
        let en = find_entity(&entities, "Color");
        assert!(en.is_some(), "should find enum 'Color'");
        assert_eq!(get_str_field(en.unwrap(), "entity_type"), "class");
    }

    // ── Union extraction ─────────────────────────────────────────────────

    #[test]
    fn test_union() {
        let source = r#"union Data {
    int i;
    float f;
    char c;
};
"#;
        let entities = parse_entities(source);
        let un = find_entity(&entities, "Data");
        assert!(un.is_some(), "should find union 'Data'");
        assert_eq!(get_str_field(un.unwrap(), "entity_type"), "class");
    }

    // ── Typedef extraction ───────────────────────────────────────────────

    #[test]
    fn test_typedef() {
        let source = "typedef unsigned long size_type;\n";
        let entities = parse_entities(source);
        let td = find_entity(&entities, "size_type");
        assert!(td.is_some(), "should find typedef 'size_type'");
        assert_eq!(get_str_field(td.unwrap(), "entity_type"), "variable");
    }

    // ── Include extraction ───────────────────────────────────────────────

    #[test]
    fn test_includes() {
        let source = r#"#include <stdio.h>
#include "myheader.h"
"#;
        let entities = parse_entities(source);
        let includes: Vec<&Value> = entities
            .iter()
            .filter(|e| get_str_field(e, "entity_type") == "import")
            .collect();
        assert!(
            includes.len() >= 2,
            "should find at least 2 includes, got: {}",
            includes.len()
        );

        // Check that import tuples are correct
        let stdio = includes
            .iter()
            .find(|e| get_str_field(e, "name") == "stdio.h");
        assert!(stdio.is_some(), "should find stdio.h include");
        let imports = get_import_tuples(stdio.unwrap());
        assert_eq!(imports, vec![("stdio.h".to_string(), String::new())]);

        let myheader = includes
            .iter()
            .find(|e| get_str_field(e, "name") == "myheader.h");
        assert!(myheader.is_some(), "should find myheader.h include");
        let imports = get_import_tuples(myheader.unwrap());
        assert_eq!(imports, vec![("myheader.h".to_string(), String::new())]);
    }

    // ── Macro extraction ─────────────────────────────────────────────────

    #[test]
    fn test_macro_variable() {
        let source = "#define MAX_SIZE 1024\n";
        let entities = parse_entities(source);
        let mac = find_entity(&entities, "MAX_SIZE");
        assert!(mac.is_some(), "should find macro 'MAX_SIZE'");
        assert_eq!(get_str_field(mac.unwrap(), "entity_type"), "variable");
    }

    #[test]
    fn test_macro_function() {
        let source = "#define SQUARE(x) ((x) * (x))\n";
        let entities = parse_entities(source);
        let mac = find_entity(&entities, "SQUARE");
        assert!(mac.is_some(), "should find macro 'SQUARE'");
        assert_eq!(get_str_field(mac.unwrap(), "entity_type"), "function");
    }

    #[test]
    fn test_multiline_macro() {
        let source = "#define MULTI_LINE \\\n    do { \\\n        x = 1; \\\n    } while(0)\n";
        let entities = parse_entities(source);
        let mac = find_entity(&entities, "MULTI_LINE");
        assert!(mac.is_some(), "should find multiline macro");
        let line_start = get_field(mac.unwrap(), "line_start")
            .as_i64()
            .unwrap();
        let line_end = get_field(mac.unwrap(), "line_end").as_i64().unwrap();
        assert_eq!(line_start, 1);
        assert!(line_end >= 4, "multiline macro should span multiple lines");
    }

    // ── Hash computation ─────────────────────────────────────────────────

    #[test]
    fn test_hash_format() {
        let entities = parse_entities("int foo() { return 0; }\n");
        let func = find_entity(&entities, "foo");
        assert!(func.is_some());
        let func = func.unwrap();
        let sig_hash = get_str_field(func, "signature_hash");
        let struct_hash = get_str_field(func, "structure_hash");
        assert_eq!(sig_hash.len(), 12, "sig_hash should be 12 hex chars");
        assert_eq!(struct_hash.len(), 12, "struct_hash should be 12 hex chars");
        assert_ne!(sig_hash, struct_hash, "hashes should differ");
    }

    // ── Line numbers ─────────────────────────────────────────────────────

    #[test]
    fn test_line_numbers() {
        let source = "int first() { return 1; }\n\nint second() { return 2; }\n";
        let entities = parse_entities(source);
        let first = find_entity(&entities, "first");
        let second = find_entity(&entities, "second");
        assert!(first.is_some());
        assert!(second.is_some());
        let first_start = get_field(first.unwrap(), "line_start")
            .as_i64()
            .unwrap();
        assert_eq!(first_start, 1);
        let second_start = get_field(second.unwrap(), "line_start")
            .as_i64()
            .unwrap();
        assert_eq!(second_start, 3);
    }

    // ── Complex file ─────────────────────────────────────────────────────

    #[test]
    fn test_complex_c_file() {
        let source = r#"#include <stdio.h>
#include "utils.h"

#define VERSION 1
#define MAX(a, b) ((a) > (b) ? (a) : (b))

typedef struct Node Node;

struct Node {
    int value;
    Node* next;
};

enum Status {
    OK = 0,
    ERROR = 1
};

int compute(int x) {
    return x * 2;
}

void process(int* data, int len) {
    for (int i = 0; i < len; i++) {
        data[i] = compute(data[i]);
    }
}
"#;
        let entities = parse_entities(source);

        // Check entity types are all present
        let types: Vec<String> = entities
            .iter()
            .map(|e| get_str_field(e, "entity_type"))
            .collect();
        assert!(types.contains(&"import".to_string()), "should have imports");
        assert!(
            types.contains(&"variable".to_string()),
            "should have variables (macros/typedefs)"
        );
        assert!(types.contains(&"class".to_string()), "should have classes");
        assert!(
            types.contains(&"function".to_string()),
            "should have functions"
        );

        // Check function calls
        let process = find_entity(&entities, "process");
        assert!(process.is_some());
        let calls = get_str_array(process.unwrap(), "calls");
        assert!(
            calls.contains(&"compute".to_string()),
            "process should call compute, got: {:?}",
            calls
        );
    }
}
