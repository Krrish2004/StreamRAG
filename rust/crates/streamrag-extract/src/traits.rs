use streamrag_core::models::ASTEntity;

/// Abstract interface for language-specific code extractors.
///
/// Every language extractor must:
/// 1. Declare which files it can handle (by extension or content inspection)
/// 2. Extract ASTEntity objects from source code
pub trait LanguageExtractor: Send + Sync {
    /// Return true if this extractor can process the given file.
    fn can_handle(&self, file_path: &str) -> bool;

    /// Extract code entities from source code.
    /// Must return empty vec on empty content or parse errors.
    /// Must not panic.
    fn extract(&self, source: &str, file_path: &str) -> Vec<ASTEntity>;

    /// Return a unique language identifier (e.g., "python", "javascript").
    fn language_id(&self) -> &'static str;

    /// Return list of file extensions this extractor handles.
    fn supported_extensions(&self) -> &[&'static str];
}
