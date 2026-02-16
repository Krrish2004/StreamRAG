use std::collections::HashMap;
use std::path::Path;

use crate::traits::LanguageExtractor;

/// Registry for language extractors.
pub struct ExtractorRegistry {
    extractors: Vec<Box<dyn LanguageExtractor>>,
    extension_cache: HashMap<String, usize>,
}

impl ExtractorRegistry {
    pub fn new() -> Self {
        Self {
            extractors: Vec::new(),
            extension_cache: HashMap::new(),
        }
    }

    /// Register a language extractor.
    pub fn register(&mut self, extractor: Box<dyn LanguageExtractor>) {
        let idx = self.extractors.len();
        for ext in extractor.supported_extensions() {
            self.extension_cache.insert(ext.to_string(), idx);
        }
        self.extractors.push(extractor);
    }

    /// Find the appropriate extractor for a file.
    /// Fast path: check extension cache. Slow path: call can_handle.
    pub fn get_extractor(&self, file_path: &str) -> Option<&dyn LanguageExtractor> {
        // H5: Use proper extension parsing to avoid substring collision
        // (e.g., ".c" matching ".cc", ".ts" matching ".tsx")
        let path = Path::new(file_path);
        if let Some(file_ext) = path.extension().and_then(|e| e.to_str()) {
            // Build the dotted extension (e.g., "ts" -> ".ts")
            let dotted = format!(".{}", file_ext);
            if let Some(&idx) = self.extension_cache.get(&dotted) {
                return Some(self.extractors[idx].as_ref());
            }
        }

        // Slow path: ask each extractor
        for extractor in &self.extractors {
            if extractor.can_handle(file_path) {
                return Some(extractor.as_ref());
            }
        }

        None
    }

}

/// Create a registry with all built-in extractors.
pub fn create_default_registry() -> ExtractorRegistry {
    let mut registry = ExtractorRegistry::new();
    registry.register(Box::new(crate::rust_lang::RustExtractor));
    registry
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_get_extractor_rust() {
        let registry = create_default_registry();
        let ext = registry.get_extractor("lib.rs").unwrap();
        assert_eq!(ext.language_id(), "rust");
    }

    #[test]
    fn test_get_extractor_non_rust_returns_none() {
        let registry = create_default_registry();
        assert!(registry.get_extractor("main.py").is_none());
        assert!(registry.get_extractor("app.tsx").is_none());
        assert!(registry.get_extractor("readme.md").is_none());
    }
}
