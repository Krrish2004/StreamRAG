//! Shadow AST: handles broken/incomplete code via binary search + regex fallback.
//!
//! Port of `streamrag/v2/shadow_ast.py` (220 lines).
//!
//! Strategy:
//! 1. Try full parse. If it works -> single VALID region.
//! 2. If parse fails: binary search for parseable regions.
//! 3. Regex extraction on invalid regions with confidence scores.
//!
//! For `.rs` files, uses `syn::parse_str::<syn::File>()` to check parseability.
//! For other languages, falls back to regex-based extractors from `streamrag_extract`.

use std::collections::HashMap;

use once_cell::sync::Lazy;
use regex::Regex;
use serde::{Deserialize, Serialize};
use streamrag_core::models::{ASTEntity, EntityType};
use streamrag_extract::registry::create_default_registry;

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

/// Parse status for a region of source code.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
pub enum ParseStatus {
    Valid,
    Invalid,
}

/// A region of source code with its parse status and extracted entities.
#[derive(Debug, Clone)]
pub struct ParseRegion {
    /// Start line (1-indexed).
    pub start_line: u32,
    /// End line (1-indexed, inclusive).
    pub end_line: u32,
    /// Whether this region parsed successfully.
    pub status: ParseStatus,
    /// Entities extracted from this region.
    pub entities: Vec<ASTEntity>,
    /// Confidence score for the extraction (0.0 - 1.0).
    pub confidence: f64,
    /// The source text of this region.
    pub source: String,
}

// ---------------------------------------------------------------------------
// Regex patterns for fallback extraction
// ---------------------------------------------------------------------------

// Rust-oriented patterns
static RUST_FN_PATTERN: Lazy<Regex> = Lazy::new(|| {
    Regex::new(r"(?m)^\s*(?:pub\s+)?(?:async\s+)?fn\s+(\w+)\s*(?:<[^>]*>)?\s*\(([^)]*)\)?")
        .expect("valid regex")
});

static RUST_STRUCT_PATTERN: Lazy<Regex> = Lazy::new(|| {
    Regex::new(r"(?m)^\s*(?:pub\s+)?struct\s+(\w+)").expect("valid regex")
});

static RUST_ENUM_PATTERN: Lazy<Regex> = Lazy::new(|| {
    Regex::new(r"(?m)^\s*(?:pub\s+)?enum\s+(\w+)").expect("valid regex")
});

static RUST_TRAIT_PATTERN: Lazy<Regex> = Lazy::new(|| {
    Regex::new(r"(?m)^\s*(?:pub\s+)?trait\s+(\w+)").expect("valid regex")
});

static RUST_IMPL_PATTERN: Lazy<Regex> = Lazy::new(|| {
    Regex::new(r"(?m)^\s*impl\s+(?:<[^>]*>\s+)?(\w+)").expect("valid regex")
});

static RUST_USE_PATTERN: Lazy<Regex> = Lazy::new(|| {
    Regex::new(r"(?m)^\s*(?:pub\s+)?use\s+").expect("valid regex")
});

// Python-oriented patterns
static PY_FUNCTION_PATTERN: Lazy<Regex> = Lazy::new(|| {
    Regex::new(r"(?m)^\s*(?:async\s+)?def\s+(\w+)\s*\(([^)]*)\)?:?").expect("valid regex")
});

static PY_CLASS_PATTERN: Lazy<Regex> = Lazy::new(|| {
    Regex::new(r"(?m)^\s*class\s+(\w+)\s*(?:\([^)]*\))?:?").expect("valid regex")
});

static PY_IMPORT_PATTERN: Lazy<Regex> = Lazy::new(|| {
    Regex::new(r"(?m)^\s*(?:from\s+[\w.]+\s+)?import\s+").expect("valid regex")
});

// Generic fallback patterns (JS/TS/Java/C/C++)
static GENERIC_FUNC_PATTERN: Lazy<Regex> = Lazy::new(|| {
    Regex::new(r"(?m)^\s*(?:(?:pub(?:lic)?|priv(?:ate)?|protected|static|async|export|default)\s+)*(?:fn|function|def|func)\s+(\w+)\s*\(([^)]*)\)?")
        .expect("valid regex")
});

static GENERIC_CLASS_PATTERN: Lazy<Regex> = Lazy::new(|| {
    Regex::new(r"(?m)^\s*(?:(?:pub(?:lic)?|priv(?:ate)?|protected|abstract|export|default)\s+)*class\s+(\w+)")
        .expect("valid regex")
});

// ---------------------------------------------------------------------------
// ShadowAST
// ---------------------------------------------------------------------------

/// Parse source code with fallback for broken/incomplete code.
///
/// Strategy:
/// 1. Try full parse. If works -> single VALID region.
/// 2. If SyntaxError: binary search for valid regions.
/// 3. Regex extraction on invalid regions with confidence scores.
pub struct ShadowAST;

impl ShadowAST {
    /// Parse source into a list of `ParseRegion`s.
    pub fn parse(&self, source: &str, file_path: &str) -> Vec<ParseRegion> {
        if source.trim().is_empty() {
            return Vec::new();
        }

        let lines: Vec<&str> = source.lines().collect();
        let total_lines = lines.len() as u32;

        // Try full parse first
        if let Some(entities) = try_parse_source(source, file_path) {
            return vec![ParseRegion {
                start_line: 1,
                end_line: total_lines,
                status: ParseStatus::Valid,
                entities,
                confidence: 1.0,
                source: source.to_string(),
            }];
        }

        // Binary search for valid regions
        self.binary_search_regions(&lines, 1, total_lines, file_path)
    }

    /// Recursively split and parse to find valid/invalid regions.
    ///
    /// **Performance note:** For fully invalid Rust code, the recursion bottoms
    /// out at individual lines, calling `syn::parse_file` for every chunk.
    /// This results in O(n log n) parse attempts for a file with n lines,
    /// which can be slow for large files. This is a known limitation; a major
    /// refactor (e.g., caching parse failure ranges or using a fault-tolerant
    /// parser) would be needed to address it.
    fn binary_search_regions(
        &self,
        lines: &[&str],
        start: u32,
        end: u32,
        file_path: &str,
    ) -> Vec<ParseRegion> {
        if start > end {
            return Vec::new();
        }

        let chunk = join_lines(lines, start, end);

        // Try parsing this chunk
        if let Some(mut entities) = try_parse_source(&chunk, file_path) {
            // Adjust line numbers to absolute positions
            for e in &mut entities {
                e.line_start += start - 1;
                e.line_end += start - 1;
            }
            return vec![ParseRegion {
                start_line: start,
                end_line: end,
                status: ParseStatus::Valid,
                entities,
                confidence: 1.0,
                source: chunk,
            }];
        }

        // Base case: single line
        if start == end {
            let entities = regex_extract(&chunk, start, file_path);
            let confidence = if entities.is_empty() {
                0.0
            } else {
                entities
                    .iter()
                    .map(|_| 0.5_f64)
                    .fold(0.0_f64, f64::max)
            };
            return vec![ParseRegion {
                start_line: start,
                end_line: end,
                status: ParseStatus::Invalid,
                entities,
                confidence,
                source: chunk,
            }];
        }

        // Split in half and recurse
        let mid = (start + end) / 2;
        let mut left = self.binary_search_regions(lines, start, mid, file_path);
        let right = self.binary_search_regions(lines, mid + 1, end, file_path);
        left.extend(right);
        left
    }
}

// ---------------------------------------------------------------------------
// IncrementalShadowAST
// ---------------------------------------------------------------------------

/// Shadow AST with incremental caching.
///
/// Caches parse regions and only re-parses affected ranges on updates.
pub struct IncrementalShadowAST {
    region_cache: HashMap<(u32, u32), ParseRegion>,
    last_source: Option<String>,
}

impl IncrementalShadowAST {
    /// Create a new incremental shadow AST.
    pub fn new() -> Self {
        Self {
            region_cache: HashMap::new(),
            last_source: None,
        }
    }

    /// Re-parse only affected regions, merge with cache.
    ///
    /// If `changed_lines` is `None`, re-parses everything.
    /// `changed_lines` is a `(start, end)` half-open 0-indexed range `[start, end)`.
    pub fn update(
        &mut self,
        source: &str,
        file_path: &str,
        changed_lines: Option<(u32, u32)>,
    ) -> Vec<ParseRegion> {
        let shadow = ShadowAST;

        if changed_lines.is_none() || self.last_source.is_none() {
            let regions = shadow.parse(source, file_path);
            self.update_cache(&regions);
            self.last_source = Some(source.to_string());
            return regions;
        }

        let lines: Vec<&str> = source.lines().collect();
        let total_lines = lines.len() as u32;

        let (changed_start, changed_stop) = changed_lines.unwrap();
        // Convert to 1-indexed
        let affected_start = changed_start + 1;
        let affected_end = changed_stop.min(total_lines);

        // Calculate line delta for adjusting regions after the edit point.
        // old_total_lines comes from the previous source.
        let old_total_lines = self
            .last_source
            .as_ref()
            .map(|s| s.lines().count() as u32)
            .unwrap_or(total_lines);
        let line_delta = total_lines as i64 - old_total_lines as i64;

        // Keep unaffected cached regions
        let mut new_regions: Vec<ParseRegion> = Vec::new();
        let mut cache_keys: Vec<(u32, u32)> = self.region_cache.keys().copied().collect();
        cache_keys.sort();

        for key in &cache_keys {
            let (start, end) = *key;
            if end < affected_start {
                // Before the edit point, keep unchanged
                if let Some(region) = self.region_cache.get(key) {
                    new_regions.push(region.clone());
                }
            } else if start > affected_end {
                // After the edit point, adjust line numbers by the delta
                if let Some(region) = self.region_cache.get(key) {
                    let mut adjusted = region.clone();
                    adjusted.start_line = (adjusted.start_line as i64 + line_delta).max(1) as u32;
                    adjusted.end_line = (adjusted.end_line as i64 + line_delta).max(1) as u32;
                    for e in &mut adjusted.entities {
                        e.line_start = (e.line_start as i64 + line_delta).max(1) as u32;
                        e.line_end = (e.line_end as i64 + line_delta).max(1) as u32;
                    }
                    new_regions.push(adjusted);
                }
            }
            // Overlapping regions are discarded and will be re-parsed below
        }

        // Re-parse affected range
        if affected_start <= total_lines {
            let reparsed = shadow.binary_search_regions(
                &lines,
                affected_start,
                affected_end.min(total_lines),
                file_path,
            );
            new_regions.extend(reparsed);
        }

        // Sort by start line
        new_regions.sort_by_key(|r| r.start_line);
        self.update_cache(&new_regions);
        self.last_source = Some(source.to_string());
        new_regions
    }

    /// Get cached regions (read-only access).
    pub fn cached_regions(&self) -> &HashMap<(u32, u32), ParseRegion> {
        &self.region_cache
    }

    fn update_cache(&mut self, regions: &[ParseRegion]) {
        self.region_cache = regions
            .iter()
            .map(|r| ((r.start_line, r.end_line), r.clone()))
            .collect();
    }
}

impl Default for IncrementalShadowAST {
    fn default() -> Self {
        Self::new()
    }
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

/// Join lines from a slice, with 1-indexed start/end (inclusive).
fn join_lines(lines: &[&str], start: u32, end: u32) -> String {
    let s = (start as usize).saturating_sub(1);
    let e = (end as usize).min(lines.len());
    lines[s..e].join("\n")
}

/// Try to parse source code. Returns entities on success, None on failure.
///
/// For `.rs` files, uses `syn::parse_file`. For other languages, uses the
/// `ExtractorRegistry` from `streamrag_extract`.
fn try_parse_source(source: &str, file_path: &str) -> Option<Vec<ASTEntity>> {
    if is_rust_file(file_path) {
        // Use syn for Rust files
        match syn::parse_file(source) {
            Ok(_) => {
                // Parse succeeded; use the extractor from streamrag_extract
                let registry = create_default_registry();
                if let Some(extractor) = registry.get_extractor(file_path) {
                    let entities = extractor.extract(source, file_path);
                    Some(entities)
                } else {
                    // Parseable but no extractor (shouldn't happen for .rs files)
                    Some(Vec::new())
                }
            }
            Err(_) => None,
        }
    } else {
        // For non-Rust files, try the registry. Regex-based extractors never
        // "fail", so we apply heuristics to detect likely broken code and
        // return None to trigger the binary search fallback.
        let registry = create_default_registry();
        if let Some(extractor) = registry.get_extractor(file_path) {
            let entities = extractor.extract(source, file_path);

            // Heuristic: detect likely broken code for non-Rust files.
            // Check for unbalanced braces which indicate broken/incomplete code.
            let open_braces = source.chars().filter(|&c| c == '{').count();
            let close_braces = source.chars().filter(|&c| c == '}').count();
            let brace_imbalance = (open_braces as i64 - close_braces as i64).unsigned_abs();

            // Check for very few entities relative to file size (likely broken)
            let line_count = source.lines().count();
            let too_few_entities = line_count > 20 && entities.is_empty();

            if brace_imbalance > 2 || too_few_entities {
                // Code appears invalid; return None to trigger binary search
                return None;
            }

            Some(entities)
        } else {
            // No extractor for this file type; try generic regex
            None
        }
    }
}

/// Check if a file path indicates a Rust source file.
fn is_rust_file(file_path: &str) -> bool {
    file_path.ends_with(".rs")
}

/// Extract entities from invalid regions using regex patterns.
fn regex_extract(text: &str, line_num: u32, file_path: &str) -> Vec<ASTEntity> {
    if is_rust_file(file_path) {
        regex_extract_rust(text, line_num)
    } else if file_path.ends_with(".py") {
        regex_extract_python(text, line_num)
    } else {
        regex_extract_generic(text, line_num)
    }
}

/// Regex-based extraction for Rust code fragments.
fn regex_extract_rust(text: &str, line_num: u32) -> Vec<ASTEntity> {
    // Function pattern
    if let Some(caps) = RUST_FN_PATTERN.captures(text) {
        let name = caps.get(1).map_or("", |m| m.as_str()).to_string();
        let args = caps.get(2).map_or("", |m| m.as_str()).to_string();
        let has_brace = text.contains('{');
        let has_close_paren = text.contains(')');

        // Confidence heuristic: not yet stored in ASTEntity but kept for
        // future use when the entity model supports per-entity confidence.
        let _confidence = if has_brace && has_close_paren {
            0.9
        } else if has_close_paren {
            0.7
        } else {
            0.5
        };

        return vec![ASTEntity {
            entity_type: EntityType::Function,
            name: name.clone(),
            line_start: line_num,
            line_end: line_num,
            signature_hash: format!("shadow:{}({})", name, args),
            structure_hash: format!("shadow_func:{}", args),
            ..ASTEntity::new(EntityType::Function, String::new(), 0, 0)
        }];
    }

    // Struct pattern
    if let Some(caps) = RUST_STRUCT_PATTERN.captures(text) {
        let name = caps.get(1).map_or("", |m| m.as_str()).to_string();

        return vec![ASTEntity {
            entity_type: EntityType::Class,
            name: name.clone(),
            line_start: line_num,
            line_end: line_num,
            signature_hash: format!("shadow:{}", name),
            structure_hash: "shadow_struct".to_string(),
            ..ASTEntity::new(EntityType::Class, String::new(), 0, 0)
        }];
    }

    // Enum pattern
    if let Some(caps) = RUST_ENUM_PATTERN.captures(text) {
        let name = caps.get(1).map_or("", |m| m.as_str()).to_string();

        return vec![ASTEntity {
            entity_type: EntityType::Class,
            name: name.clone(),
            line_start: line_num,
            line_end: line_num,
            signature_hash: format!("shadow:{}", name),
            structure_hash: "shadow_enum".to_string(),
            ..ASTEntity::new(EntityType::Class, String::new(), 0, 0)
        }];
    }

    // Trait pattern
    if let Some(caps) = RUST_TRAIT_PATTERN.captures(text) {
        let name = caps.get(1).map_or("", |m| m.as_str()).to_string();

        return vec![ASTEntity {
            entity_type: EntityType::Class,
            name: name.clone(),
            line_start: line_num,
            line_end: line_num,
            signature_hash: format!("shadow:{}", name),
            structure_hash: "shadow_trait".to_string(),
            ..ASTEntity::new(EntityType::Class, String::new(), 0, 0)
        }];
    }

    // Impl pattern
    if let Some(caps) = RUST_IMPL_PATTERN.captures(text) {
        let name = caps.get(1).map_or("", |m| m.as_str()).to_string();

        return vec![ASTEntity {
            entity_type: EntityType::Class,
            name: name.clone(),
            line_start: line_num,
            line_end: line_num,
            signature_hash: format!("shadow:impl:{}", name),
            structure_hash: "shadow_impl".to_string(),
            ..ASTEntity::new(EntityType::Class, String::new(), 0, 0)
        }];
    }

    // Use/import pattern
    if RUST_USE_PATTERN.is_match(text) {
        return vec![ASTEntity {
            entity_type: EntityType::Import,
            name: format!("__import_{}__", line_num),
            line_start: line_num,
            line_end: line_num,
            signature_hash: format!("shadow:import:{}", line_num),
            structure_hash: "shadow_import".to_string(),
            ..ASTEntity::new(EntityType::Import, String::new(), 0, 0)
        }];
    }

    Vec::new()
}

/// Regex-based extraction for Python code fragments.
fn regex_extract_python(text: &str, line_num: u32) -> Vec<ASTEntity> {
    // Function pattern
    if let Some(caps) = PY_FUNCTION_PATTERN.captures(text) {
        let name = caps.get(1).map_or("", |m| m.as_str()).to_string();
        let args = caps.get(2).map_or("", |m| m.as_str()).to_string();
        let has_colon = text.split("def").nth(1).is_some_and(|s| s.contains(':'));
        let has_close_paren = text.contains(')');

        // Confidence heuristic: not yet stored in ASTEntity but kept for
        // future use when the entity model supports per-entity confidence.
        let _confidence = if has_colon && has_close_paren {
            0.9
        } else if has_close_paren {
            0.7
        } else {
            0.5
        };

        return vec![ASTEntity {
            entity_type: EntityType::Function,
            name: name.clone(),
            line_start: line_num,
            line_end: line_num,
            signature_hash: format!("shadow:{}({})", name, args),
            structure_hash: format!("shadow_func:{}", args),
            ..ASTEntity::new(EntityType::Function, String::new(), 0, 0)
        }];
    }

    // Class pattern
    if let Some(caps) = PY_CLASS_PATTERN.captures(text) {
        let name = caps.get(1).map_or("", |m| m.as_str()).to_string();
        let _has_colon = text.trim_end().ends_with(':');

        return vec![ASTEntity {
            entity_type: EntityType::Class,
            name: name.clone(),
            line_start: line_num,
            line_end: line_num,
            signature_hash: format!("shadow:{}", name),
            structure_hash: "shadow_class".to_string(),
            ..ASTEntity::new(EntityType::Class, String::new(), 0, 0)
        }];
    }

    // Import pattern
    if PY_IMPORT_PATTERN.is_match(text) {
        return vec![ASTEntity {
            entity_type: EntityType::Import,
            name: format!("__import_{}__", line_num),
            line_start: line_num,
            line_end: line_num,
            signature_hash: format!("shadow:import:{}", line_num),
            structure_hash: "shadow_import".to_string(),
            ..ASTEntity::new(EntityType::Import, String::new(), 0, 0)
        }];
    }

    Vec::new()
}

/// Regex-based extraction for generic languages (JS/TS/Java/C/C++).
fn regex_extract_generic(text: &str, line_num: u32) -> Vec<ASTEntity> {
    // Function pattern
    if let Some(caps) = GENERIC_FUNC_PATTERN.captures(text) {
        let name = caps.get(1).map_or("", |m| m.as_str()).to_string();
        let args = caps.get(2).map_or("", |m| m.as_str()).to_string();

        return vec![ASTEntity {
            entity_type: EntityType::Function,
            name: name.clone(),
            line_start: line_num,
            line_end: line_num,
            signature_hash: format!("shadow:{}({})", name, args),
            structure_hash: format!("shadow_func:{}", args),
            ..ASTEntity::new(EntityType::Function, String::new(), 0, 0)
        }];
    }

    // Class pattern
    if let Some(caps) = GENERIC_CLASS_PATTERN.captures(text) {
        let name = caps.get(1).map_or("", |m| m.as_str()).to_string();

        return vec![ASTEntity {
            entity_type: EntityType::Class,
            name: name.clone(),
            line_start: line_num,
            line_end: line_num,
            signature_hash: format!("shadow:{}", name),
            structure_hash: "shadow_class".to_string(),
            ..ASTEntity::new(EntityType::Class, String::new(), 0, 0)
        }];
    }

    Vec::new()
}

// ---------------------------------------------------------------------------
// Tests
// ---------------------------------------------------------------------------

#[cfg(test)]
mod tests {
    use super::*;

    // ── ShadowAST: valid Rust source ─────────────────────────────────

    #[test]
    fn test_parse_valid_rust() {
        let src = r#"
fn hello() {
    println!("hello");
}

fn world() -> i32 {
    42
}
"#;
        let shadow = ShadowAST;
        let regions = shadow.parse(src, "test.rs");
        assert_eq!(regions.len(), 1);
        assert_eq!(regions[0].status, ParseStatus::Valid);
        assert_eq!(regions[0].confidence, 1.0);
        assert!(!regions[0].entities.is_empty());
    }

    // ── ShadowAST: empty source ─────────────────────────────────────

    #[test]
    fn test_parse_empty() {
        let shadow = ShadowAST;
        assert!(shadow.parse("", "test.rs").is_empty());
        assert!(shadow.parse("   \n  ", "test.rs").is_empty());
    }

    // ── ShadowAST: broken Rust produces multiple regions ────────────

    #[test]
    fn test_parse_broken_rust() {
        let src = "fn valid_fn() {\n    42\n}\nthis is {{ broken }}}} code\nfn another() {\n    1\n}\n";
        let shadow = ShadowAST;
        let regions = shadow.parse(src, "test.rs");

        // Should have multiple regions (some valid, some invalid)
        assert!(regions.len() > 1);

        // At least one region should be valid
        let valid_count = regions.iter().filter(|r| r.status == ParseStatus::Valid).count();
        let invalid_count = regions
            .iter()
            .filter(|r| r.status == ParseStatus::Invalid)
            .count();
        assert!(valid_count >= 1, "expected at least one valid region");
        assert!(invalid_count >= 1, "expected at least one invalid region");
    }

    // ── ShadowAST: region line numbers are correct ──────────────────

    #[test]
    fn test_region_line_coverage() {
        let src = "fn foo() {\n    1\n}\nbroken {{{\nfn bar() {\n    2\n}\n";
        let shadow = ShadowAST;
        let regions = shadow.parse(src, "test.rs");

        // All regions should be within source bounds
        let total_lines = src.lines().count() as u32;
        for region in &regions {
            assert!(region.start_line >= 1);
            assert!(region.end_line <= total_lines);
            assert!(region.start_line <= region.end_line);
        }
    }

    // ── Regex extraction: Rust function ──────────────────────────────

    #[test]
    fn test_regex_extract_rust_fn() {
        let entities = regex_extract_rust("fn process(x: i32) {", 5);
        assert_eq!(entities.len(), 1);
        assert_eq!(entities[0].entity_type, EntityType::Function);
        assert_eq!(entities[0].name, "process");
        assert_eq!(entities[0].line_start, 5);
    }

    #[test]
    fn test_regex_extract_rust_pub_fn() {
        let entities = regex_extract_rust("pub fn compute(a: f64, b: f64) -> f64 {", 10);
        assert_eq!(entities.len(), 1);
        assert_eq!(entities[0].name, "compute");
    }

    #[test]
    fn test_regex_extract_rust_async_fn() {
        let entities = regex_extract_rust("pub async fn fetch(url: &str) {", 1);
        assert_eq!(entities.len(), 1);
        assert_eq!(entities[0].name, "fetch");
    }

    // ── Regex extraction: Rust struct ────────────────────────────────

    #[test]
    fn test_regex_extract_rust_struct() {
        let entities = regex_extract_rust("pub struct Config {", 3);
        assert_eq!(entities.len(), 1);
        assert_eq!(entities[0].entity_type, EntityType::Class);
        assert_eq!(entities[0].name, "Config");
    }

    // ── Regex extraction: Rust enum ─────────────────────────────────

    #[test]
    fn test_regex_extract_rust_enum() {
        let entities = regex_extract_rust("enum ParseStatus {", 1);
        assert_eq!(entities.len(), 1);
        assert_eq!(entities[0].entity_type, EntityType::Class);
        assert_eq!(entities[0].name, "ParseStatus");
    }

    // ── Regex extraction: Rust trait ────────────────────────────────

    #[test]
    fn test_regex_extract_rust_trait() {
        let entities = regex_extract_rust("pub trait Drawable {", 7);
        assert_eq!(entities.len(), 1);
        assert_eq!(entities[0].entity_type, EntityType::Class);
        assert_eq!(entities[0].name, "Drawable");
    }

    // ── Regex extraction: Rust use ──────────────────────────────────

    #[test]
    fn test_regex_extract_rust_use() {
        let entities = regex_extract_rust("use std::collections::HashMap;", 1);
        assert_eq!(entities.len(), 1);
        assert_eq!(entities[0].entity_type, EntityType::Import);
        assert_eq!(entities[0].name, "__import_1__");
    }

    // ── Regex extraction: Python function ───────────────────────────

    #[test]
    fn test_regex_extract_python_fn() {
        let entities = regex_extract_python("def process(x, y):", 10);
        assert_eq!(entities.len(), 1);
        assert_eq!(entities[0].entity_type, EntityType::Function);
        assert_eq!(entities[0].name, "process");
    }

    #[test]
    fn test_regex_extract_python_class() {
        let entities = regex_extract_python("class MyService(Base):", 5);
        assert_eq!(entities.len(), 1);
        assert_eq!(entities[0].entity_type, EntityType::Class);
        assert_eq!(entities[0].name, "MyService");
    }

    #[test]
    fn test_regex_extract_python_import() {
        let entities = regex_extract_python("from typing import List, Optional", 1);
        assert_eq!(entities.len(), 1);
        assert_eq!(entities[0].entity_type, EntityType::Import);
    }

    // ── Regex extraction: no match ──────────────────────────────────

    #[test]
    fn test_regex_extract_no_match() {
        let entities = regex_extract_rust("x = 42", 1);
        assert!(entities.is_empty());
    }

    // ── IncrementalShadowAST: full re-parse ─────────────────────────

    #[test]
    fn test_incremental_full_reparse() {
        let mut inc = IncrementalShadowAST::new();
        let src = "fn foo() {\n    42\n}\n";
        let regions = inc.update(src, "test.rs", None);
        assert_eq!(regions.len(), 1);
        assert_eq!(regions[0].status, ParseStatus::Valid);
        assert!(!inc.cached_regions().is_empty());
    }

    // ── IncrementalShadowAST: incremental update ────────────────────

    #[test]
    fn test_incremental_update() {
        let mut inc = IncrementalShadowAST::new();
        let src1 = "fn foo() {\n    42\n}\nfn bar() {\n    1\n}\n";
        let _ = inc.update(src1, "test.rs", None);

        // Simulate a change on line 4 (0-indexed: line 3)
        let src2 = "fn foo() {\n    42\n}\nfn baz() {\n    1\n}\n";
        let regions = inc.update(src2, "test.rs", Some((3, 5)));

        // Should produce regions covering the file
        assert!(!regions.is_empty());
    }

    // ── IncrementalShadowAST: cache populated ───────────────────────

    #[test]
    fn test_incremental_cache() {
        let mut inc = IncrementalShadowAST::new();
        let src = "fn a() {\n    1\n}\nfn b() {\n    2\n}\n";
        let regions = inc.update(src, "test.rs", None);
        assert_eq!(inc.cached_regions().len(), regions.len());
    }

    // ── ShadowAST with non-Rust file ────────────────────────────────

    #[test]
    fn test_parse_python_file() {
        let src = "def hello():\n    print('hi')\n\nclass Foo:\n    pass\n";
        let shadow = ShadowAST;
        let regions = shadow.parse(src, "test.py");
        // Python extractor should handle this
        assert!(!regions.is_empty());
    }

    // ── Generic regex fallback ──────────────────────────────────────

    #[test]
    fn test_regex_extract_generic_function() {
        let entities = regex_extract_generic("function getData(url) {", 1);
        assert_eq!(entities.len(), 1);
        assert_eq!(entities[0].name, "getData");
    }

    #[test]
    fn test_regex_extract_generic_class() {
        let entities = regex_extract_generic("class UserService {", 1);
        assert_eq!(entities.len(), 1);
        assert_eq!(entities[0].entity_type, EntityType::Class);
        assert_eq!(entities[0].name, "UserService");
    }

    // ── ShadowAST: single broken line ───────────────────────────────

    #[test]
    fn test_single_broken_line_rust() {
        let shadow = ShadowAST;
        let regions = shadow.parse("fn incomplete(", "test.rs");
        assert_eq!(regions.len(), 1);
        assert_eq!(regions[0].status, ParseStatus::Invalid);
        // Should still extract via regex
        assert!(!regions[0].entities.is_empty());
        assert_eq!(regions[0].entities[0].name, "incomplete");
    }

    // ── Confidence scores ───────────────────────────────────────────

    #[test]
    fn test_valid_region_confidence() {
        let shadow = ShadowAST;
        let regions = shadow.parse("fn ok() {}\n", "test.rs");
        assert_eq!(regions[0].confidence, 1.0);
    }

    #[test]
    fn test_invalid_region_confidence() {
        let shadow = ShadowAST;
        let regions = shadow.parse("just random text", "test.rs");
        assert_eq!(regions.len(), 1);
        assert_eq!(regions[0].status, ParseStatus::Invalid);
        assert_eq!(regions[0].confidence, 0.0);
    }

    // ── impl pattern ────────────────────────────────────────────────

    #[test]
    fn test_regex_extract_rust_impl() {
        let entities = regex_extract_rust("impl MyStruct {", 1);
        assert_eq!(entities.len(), 1);
        assert_eq!(entities[0].entity_type, EntityType::Class);
        assert_eq!(entities[0].name, "MyStruct");
    }
}
