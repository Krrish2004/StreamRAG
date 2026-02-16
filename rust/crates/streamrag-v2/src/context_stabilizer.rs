//! Context stabilizer: prevents AI suggestion flickering during typing.
//!
//! Port of `streamrag/v2/context_stabilizer.py`.
//!
//! The context stabilizer determines when the editing context has stabilized
//! enough to serve to an AI model. It caches a stable context and only rebuilds
//! when sufficient time has passed. The adaptive variant adjusts the stability
//! window based on typing speed.

use once_cell::sync::Lazy;
use std::collections::HashSet;

/// Built-in tokens with confidence 1.0.
static BUILTINS: Lazy<HashSet<&'static str>> = Lazy::new(|| {
    [
        "self", "cls", "None", "True", "False", "print", "len", "range",
        "str", "int", "float", "bool", "list", "dict", "set", "tuple",
        "type", "isinstance", "issubclass", "super", "property",
        "staticmethod", "classmethod", "enumerate", "zip", "map", "filter",
        "sorted", "reversed", "any", "all", "min", "max", "sum", "abs",
        "open", "input", "repr", "hash", "id", "dir", "vars", "getattr",
        "setattr", "hasattr", "delattr", "callable",
    ]
    .into_iter()
    .collect()
});

/// Suffixes that indicate stable identifiers.
static STABLE_SUFFIXES: Lazy<Vec<&'static str>> = Lazy::new(|| {
    vec![
        "_id", "_name", "_list", "_map", "_set", "_dict", "_type", "_count", "_path", "_file",
    ]
});

/// Context that doesn't change during typing (cached).
#[derive(Debug, Clone, PartialEq)]
#[derive(Default)]
pub struct StableContext {
    pub file_path: String,
    pub enclosing_function: String,
    pub enclosing_class: String,
    pub imports: Vec<String>,
    pub available_symbols: Vec<String>,
}


impl StableContext {
    /// Create a new StableContext with only a file path set.
    pub fn with_file_path(file_path: &str) -> Self {
        Self {
            file_path: file_path.to_string(),
            ..Default::default()
        }
    }
}

/// Context that updates each call.
#[derive(Debug, Clone, PartialEq)]
pub struct VolatileContext {
    pub line: u32,
    pub column: u32,
    pub current_token: String,
    pub token_confidence: f64,
}

impl Default for VolatileContext {
    fn default() -> Self {
        Self {
            line: 0,
            column: 0,
            current_token: String::new(),
            token_confidence: 0.0,
        }
    }
}

/// Combined stable + volatile context.
#[derive(Debug, Clone, PartialEq)]
#[derive(Default)]
pub struct FullContext {
    pub stable: StableContext,
    pub volatile: VolatileContext,
    pub is_within_stability_window: bool,
}


/// Assess the confidence/stability of a token.
///
/// Rules (evaluated in order, first match wins):
/// - Empty token -> 0.0
/// - Builtins -> 1.0
/// - Ends with stable suffix (_id, _name, etc.) -> 0.95
/// - Ends with _ -> 0.3
/// - Length < 2 -> 0.2
/// - Contains _ (not ending) -> 0.85
/// - ALL CAPS (len >= 2) -> 0.9
/// - Has internal uppercase (CamelCase) -> 0.85
/// - Default -> 0.6
pub fn assess_token_confidence(token: &str) -> f64 {
    if token.is_empty() {
        return 0.0;
    }

    if BUILTINS.contains(token) {
        return 1.0;
    }

    if STABLE_SUFFIXES.iter().any(|suffix| token.ends_with(suffix)) {
        return 0.95;
    }

    if token.ends_with('_') {
        return 0.3;
    }

    if token.len() < 2 {
        return 0.2;
    }

    if token.contains('_') {
        return 0.85;
    }

    if token.len() >= 2 && token.chars().all(|c| c.is_uppercase() || !c.is_alphabetic()) {
        return 0.9;
    }

    // CamelCase detection: any uppercase char after the first character
    if token.chars().skip(1).any(|c| c.is_uppercase()) {
        return 0.85;
    }

    0.6
}

/// Prevents AI context flickering during typing.
///
/// Within the stability window (default 300ms), returns cached structural
/// context with reduced confidence. After window expires, rebuilds fresh.
pub struct ContextStabilizer {
    pub stability_window_ms: f64,
    cached_stable: Option<StableContext>,
    last_rebuild_time: f64,
}

impl ContextStabilizer {
    /// Create a new context stabilizer with the given stability window (milliseconds).
    pub fn new(stability_window_ms: f64) -> Self {
        Self {
            stability_window_ms,
            cached_stable: None,
            last_rebuild_time: 0.0,
        }
    }

    /// Get context, using cache within the stability window.
    ///
    /// `now_ms` is the current timestamp in milliseconds (e.g. from
    /// `SystemTime::now()` or a test-injected value).
    ///
    /// If `stable_builder` is provided, it will be called to rebuild the
    /// stable context when the stability window has expired.
    pub fn get_context(
        &mut self,
        file_path: &str,
        line: u32,
        column: u32,
        current_token: &str,
        now_ms: f64,
        stable_builder: Option<&dyn Fn(&str) -> StableContext>,
    ) -> FullContext {
        let elapsed = now_ms - self.last_rebuild_time;

        let in_window = elapsed < self.stability_window_ms && self.cached_stable.is_some();

        let stable = if in_window {
            // Safe to unwrap because we checked is_some() above
            self.cached_stable.clone().unwrap()
        } else {
            // Rebuild stable context
            let new_stable = match stable_builder {
                Some(builder) => builder(file_path),
                None => StableContext::with_file_path(file_path),
            };
            self.cached_stable = Some(new_stable.clone());
            self.last_rebuild_time = now_ms;
            new_stable
        };

        // Volatile context always computed fresh
        let mut confidence = assess_token_confidence(current_token);
        if in_window {
            confidence *= 0.5; // Halve confidence during stability window
        }

        let volatile = VolatileContext {
            line,
            column,
            current_token: current_token.to_string(),
            token_confidence: confidence,
        };

        FullContext {
            stable,
            volatile,
            is_within_stability_window: in_window,
        }
    }

    /// Force rebuild on next call.
    pub fn invalidate(&mut self) {
        self.cached_stable = None;
        self.last_rebuild_time = 0.0;
    }

}

impl Default for ContextStabilizer {
    fn default() -> Self {
        Self::new(300.0)
    }
}

/// Adjusts stability window based on typing speed.
///
/// Fast (<100ms gaps) = min window
/// Slow (>500ms gaps) = max window
/// Linear interpolation between.
pub struct AdaptiveContextStabilizer {
    pub base: ContextStabilizer,
    min_window: f64,
    max_window: f64,
    fast_threshold: f64,
    slow_threshold: f64,
    last_keystroke_time: f64,
}

impl AdaptiveContextStabilizer {
    /// Create a new adaptive context stabilizer.
    pub fn new(
        min_window_ms: f64,
        max_window_ms: f64,
        fast_threshold_ms: f64,
        slow_threshold_ms: f64,
    ) -> Self {
        Self {
            base: ContextStabilizer::new(min_window_ms),
            min_window: min_window_ms,
            max_window: max_window_ms,
            fast_threshold: fast_threshold_ms,
            slow_threshold: slow_threshold_ms,
            last_keystroke_time: 0.0,
        }
    }

    /// Record a keystroke and adjust the stability window.
    pub fn record_keystroke(&mut self, timestamp_ms: f64) {
        if self.last_keystroke_time > 0.0 {
            let gap = timestamp_ms - self.last_keystroke_time;
            self.adjust_window(gap);
        }
        self.last_keystroke_time = timestamp_ms;
    }

    /// Linearly interpolate window based on gap.
    fn adjust_window(&mut self, gap_ms: f64) {
        if gap_ms <= self.fast_threshold {
            self.base.stability_window_ms = self.min_window;
        } else if gap_ms >= self.slow_threshold {
            self.base.stability_window_ms = self.max_window;
        } else if (self.slow_threshold - self.fast_threshold).abs() < f64::EPSILON {
            // Guard against division by zero when fast_threshold == slow_threshold
            self.base.stability_window_ms = self.min_window;
        } else {
            let ratio =
                (gap_ms - self.fast_threshold) / (self.slow_threshold - self.fast_threshold);
            self.base.stability_window_ms =
                self.min_window + ratio * (self.max_window - self.min_window);
        }
    }

    /// Delegate to the base stabilizer's get_context.
    pub fn get_context(
        &mut self,
        file_path: &str,
        line: u32,
        column: u32,
        current_token: &str,
        now_ms: f64,
        stable_builder: Option<&dyn Fn(&str) -> StableContext>,
    ) -> FullContext {
        self.base
            .get_context(file_path, line, column, current_token, now_ms, stable_builder)
    }

    /// Delegate to the base stabilizer's invalidate.
    pub fn invalidate(&mut self) {
        self.base.invalidate();
    }

    /// Current stability window in milliseconds.
    pub fn current_window_ms(&self) -> f64 {
        self.base.stability_window_ms
    }
}

impl Default for AdaptiveContextStabilizer {
    fn default() -> Self {
        Self::new(100.0, 500.0, 100.0, 500.0)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    // ---- assess_token_confidence tests ----

    #[test]
    fn test_empty_token() {
        assert_eq!(assess_token_confidence(""), 0.0);
    }

    #[test]
    fn test_builtin_tokens() {
        assert_eq!(assess_token_confidence("self"), 1.0);
        assert_eq!(assess_token_confidence("print"), 1.0);
        assert_eq!(assess_token_confidence("len"), 1.0);
        assert_eq!(assess_token_confidence("None"), 1.0);
        assert_eq!(assess_token_confidence("True"), 1.0);
        assert_eq!(assess_token_confidence("False"), 1.0);
        assert_eq!(assess_token_confidence("isinstance"), 1.0);
        assert_eq!(assess_token_confidence("callable"), 1.0);
    }

    #[test]
    fn test_stable_suffix() {
        assert_eq!(assess_token_confidence("user_id"), 0.95);
        assert_eq!(assess_token_confidence("file_name"), 0.95);
        assert_eq!(assess_token_confidence("item_list"), 0.95);
        assert_eq!(assess_token_confidence("cache_map"), 0.95);
        assert_eq!(assess_token_confidence("node_set"), 0.95);
        assert_eq!(assess_token_confidence("config_dict"), 0.95);
        assert_eq!(assess_token_confidence("entity_type"), 0.95);
        assert_eq!(assess_token_confidence("ref_count"), 0.95);
        assert_eq!(assess_token_confidence("base_path"), 0.95);
        assert_eq!(assess_token_confidence("log_file"), 0.95);
    }

    #[test]
    fn test_trailing_underscore() {
        assert_eq!(assess_token_confidence("foo_"), 0.3);
        assert_eq!(assess_token_confidence("_"), 0.3);
    }

    #[test]
    fn test_single_char() {
        assert_eq!(assess_token_confidence("x"), 0.2);
        assert_eq!(assess_token_confidence("a"), 0.2);
    }

    #[test]
    fn test_contains_underscore() {
        assert_eq!(assess_token_confidence("my_var"), 0.85);
        assert_eq!(assess_token_confidence("some_function"), 0.85);
    }

    #[test]
    fn test_all_caps() {
        assert_eq!(assess_token_confidence("MAX"), 0.9);
        assert_eq!(assess_token_confidence("API"), 0.9);
        assert_eq!(assess_token_confidence("IO"), 0.9);
    }

    #[test]
    fn test_camel_case() {
        assert_eq!(assess_token_confidence("myFunction"), 0.85);
        assert_eq!(assess_token_confidence("getData"), 0.85);
        assert_eq!(assess_token_confidence("parseJSON"), 0.85);
    }

    #[test]
    fn test_default_confidence() {
        assert_eq!(assess_token_confidence("foo"), 0.6);
        assert_eq!(assess_token_confidence("bar"), 0.6);
        assert_eq!(assess_token_confidence("hello"), 0.6);
    }

    // ---- StableContext tests ----

    #[test]
    fn test_stable_context_default() {
        let ctx = StableContext::default();
        assert_eq!(ctx.file_path, "");
        assert_eq!(ctx.enclosing_function, "");
        assert_eq!(ctx.enclosing_class, "");
        assert!(ctx.imports.is_empty());
        assert!(ctx.available_symbols.is_empty());
    }

    #[test]
    fn test_stable_context_with_file_path() {
        let ctx = StableContext::with_file_path("src/main.py");
        assert_eq!(ctx.file_path, "src/main.py");
        assert_eq!(ctx.enclosing_function, "");
    }

    // ---- ContextStabilizer tests ----

    #[test]
    fn test_context_stabilizer_default() {
        let cs = ContextStabilizer::default();
        assert_eq!(cs.stability_window_ms, 300.0);
        assert!(cs.cached_stable.is_none());
    }

    #[test]
    fn test_first_call_rebuilds_context() {
        let mut cs = ContextStabilizer::default();
        let ctx = cs.get_context("src/main.py", 10, 5, "foo", 1000.0, None);

        assert!(!ctx.is_within_stability_window);
        assert_eq!(ctx.stable.file_path, "src/main.py");
        assert_eq!(ctx.volatile.line, 10);
        assert_eq!(ctx.volatile.column, 5);
        assert_eq!(ctx.volatile.current_token, "foo");
        // "foo" -> 0.6 (default), not halved since outside window
        assert!((ctx.volatile.token_confidence - 0.6).abs() < 1e-9);
    }

    #[test]
    fn test_within_stability_window_uses_cache() {
        let mut cs = ContextStabilizer::new(300.0);

        // First call at t=1000
        let ctx1 = cs.get_context("src/main.py", 10, 5, "foo", 1000.0, None);
        assert!(!ctx1.is_within_stability_window);

        // Second call at t=1100 (100ms later, within 300ms window)
        let ctx2 = cs.get_context("src/main.py", 11, 3, "bar", 1100.0, None);
        assert!(ctx2.is_within_stability_window);
        // Cached stable context should be the same
        assert_eq!(ctx2.stable.file_path, "src/main.py");
        // "bar" -> 0.6 * 0.5 = 0.3 (halved during window)
        assert!((ctx2.volatile.token_confidence - 0.3).abs() < 1e-9);
    }

    #[test]
    fn test_outside_stability_window_rebuilds() {
        let mut cs = ContextStabilizer::new(300.0);

        // First call at t=1000
        cs.get_context("src/main.py", 10, 5, "foo", 1000.0, None);

        // Call at t=1400 (400ms later, outside 300ms window)
        let ctx = cs.get_context("src/other.py", 1, 0, "baz", 1400.0, None);
        assert!(!ctx.is_within_stability_window);
        assert_eq!(ctx.stable.file_path, "src/other.py");
        // "baz" -> 0.6, not halved
        assert!((ctx.volatile.token_confidence - 0.6).abs() < 1e-9);
    }

    #[test]
    fn test_custom_stable_builder() {
        let mut cs = ContextStabilizer::new(300.0);

        let builder = |path: &str| -> StableContext {
            StableContext {
                file_path: path.to_string(),
                enclosing_function: "test_fn".to_string(),
                enclosing_class: "TestClass".to_string(),
                imports: vec!["os".to_string()],
                available_symbols: vec!["foo".to_string(), "bar".to_string()],
            }
        };

        let ctx = cs.get_context("src/main.py", 10, 5, "foo", 1000.0, Some(&builder));
        assert_eq!(ctx.stable.enclosing_function, "test_fn");
        assert_eq!(ctx.stable.enclosing_class, "TestClass");
        assert_eq!(ctx.stable.imports, vec!["os".to_string()]);
        assert_eq!(
            ctx.stable.available_symbols,
            vec!["foo".to_string(), "bar".to_string()]
        );
    }

    #[test]
    fn test_invalidate_forces_rebuild() {
        let mut cs = ContextStabilizer::new(300.0);

        // First call at t=1000
        cs.get_context("src/main.py", 10, 5, "foo", 1000.0, None);

        // Invalidate
        cs.invalidate();

        // Even though only 50ms passed, should rebuild (not within window)
        let ctx = cs.get_context("src/other.py", 1, 0, "bar", 1050.0, None);
        assert!(!ctx.is_within_stability_window);
        assert_eq!(ctx.stable.file_path, "src/other.py");
    }

    #[test]
    fn test_builtin_token_confidence_in_context() {
        let mut cs = ContextStabilizer::default();
        let ctx = cs.get_context("f.py", 1, 0, "print", 1000.0, None);
        // "print" is a builtin -> 1.0
        assert!((ctx.volatile.token_confidence - 1.0).abs() < 1e-9);
    }

    #[test]
    fn test_builtin_token_halved_in_window() {
        let mut cs = ContextStabilizer::new(300.0);
        cs.get_context("f.py", 1, 0, "x", 1000.0, None);

        // Within window
        let ctx = cs.get_context("f.py", 1, 0, "print", 1100.0, None);
        // "print" -> 1.0 * 0.5 = 0.5
        assert!((ctx.volatile.token_confidence - 0.5).abs() < 1e-9);
    }

    // ---- AdaptiveContextStabilizer tests ----

    #[test]
    fn test_adaptive_default() {
        let acs = AdaptiveContextStabilizer::default();
        assert_eq!(acs.min_window, 100.0);
        assert_eq!(acs.max_window, 500.0);
        assert_eq!(acs.fast_threshold, 100.0);
        assert_eq!(acs.slow_threshold, 500.0);
        assert_eq!(acs.current_window_ms(), 100.0);
    }

    #[test]
    fn test_fast_typing_sets_min_window() {
        let mut acs = AdaptiveContextStabilizer::new(100.0, 500.0, 100.0, 500.0);
        // First keystroke (no adjustment since no previous)
        acs.record_keystroke(1000.0);
        // Fast typing: gap = 50ms <= fast_threshold (100ms)
        acs.record_keystroke(1050.0);
        assert!((acs.current_window_ms() - 100.0).abs() < 1e-9);
    }

    #[test]
    fn test_slow_typing_sets_max_window() {
        let mut acs = AdaptiveContextStabilizer::new(100.0, 500.0, 100.0, 500.0);
        acs.record_keystroke(1000.0);
        // Slow typing: gap = 600ms >= slow_threshold (500ms)
        acs.record_keystroke(1600.0);
        assert!((acs.current_window_ms() - 500.0).abs() < 1e-9);
    }

    #[test]
    fn test_medium_typing_interpolates() {
        let mut acs = AdaptiveContextStabilizer::new(100.0, 500.0, 100.0, 500.0);
        acs.record_keystroke(1000.0);
        // Gap = 300ms, midpoint between 100 and 500
        // ratio = (300 - 100) / (500 - 100) = 200/400 = 0.5
        // window = 100 + 0.5 * (500 - 100) = 100 + 200 = 300
        acs.record_keystroke(1300.0);
        assert!((acs.current_window_ms() - 300.0).abs() < 1e-9);
    }

    #[test]
    fn test_adaptive_get_context() {
        let mut acs = AdaptiveContextStabilizer::default();
        let ctx = acs.get_context("f.py", 1, 0, "foo", 1000.0, None);
        assert!(!ctx.is_within_stability_window);
        assert_eq!(ctx.stable.file_path, "f.py");
    }

    #[test]
    fn test_adaptive_invalidate() {
        let mut acs = AdaptiveContextStabilizer::default();
        acs.get_context("f.py", 1, 0, "foo", 1000.0, None);
        acs.invalidate();
        assert!(acs.base.cached_stable.is_none());
    }

    #[test]
    fn test_first_keystroke_no_adjustment() {
        let mut acs = AdaptiveContextStabilizer::new(100.0, 500.0, 100.0, 500.0);
        acs.record_keystroke(1000.0);
        // No previous keystroke, so no adjustment; window stays at initial value
        assert!((acs.current_window_ms() - 100.0).abs() < 1e-9);
    }

    #[test]
    fn test_adaptive_window_updates_with_speed_changes() {
        let mut acs = AdaptiveContextStabilizer::new(100.0, 500.0, 100.0, 500.0);

        // Start slow
        acs.record_keystroke(1000.0);
        acs.record_keystroke(1600.0); // gap=600ms -> max window
        assert!((acs.current_window_ms() - 500.0).abs() < 1e-9);

        // Speed up
        acs.record_keystroke(1650.0); // gap=50ms -> min window
        assert!((acs.current_window_ms() - 100.0).abs() < 1e-9);
    }

    #[test]
    fn test_interpolation_at_exact_fast_threshold() {
        let mut acs = AdaptiveContextStabilizer::new(100.0, 500.0, 100.0, 500.0);
        acs.record_keystroke(1000.0);
        // Gap = exactly 100ms (fast_threshold)
        acs.record_keystroke(1100.0);
        assert!((acs.current_window_ms() - 100.0).abs() < 1e-9);
    }

    #[test]
    fn test_interpolation_at_exact_slow_threshold() {
        let mut acs = AdaptiveContextStabilizer::new(100.0, 500.0, 100.0, 500.0);
        acs.record_keystroke(1000.0);
        // Gap = exactly 500ms (slow_threshold)
        acs.record_keystroke(1500.0);
        assert!((acs.current_window_ms() - 500.0).abs() < 1e-9);
    }

    #[test]
    fn test_adaptive_stability_window_affects_context() {
        let mut acs = AdaptiveContextStabilizer::new(100.0, 500.0, 100.0, 500.0);

        // Fast typing -> min window (100ms)
        acs.record_keystroke(1000.0);
        acs.record_keystroke(1050.0);

        // Get context at t=1100
        let ctx1 = acs.get_context("f.py", 1, 0, "foo", 1100.0, None);
        assert!(!ctx1.is_within_stability_window);

        // At t=1150 (50ms later, within 100ms window)
        let ctx2 = acs.get_context("f.py", 2, 0, "bar", 1150.0, None);
        assert!(ctx2.is_within_stability_window);

        // At t=1250 (150ms later, outside 100ms window)
        let ctx3 = acs.get_context("f.py", 3, 0, "baz", 1250.0, None);
        assert!(!ctx3.is_within_stability_window);
    }

    #[test]
    fn test_quarter_interpolation() {
        let mut acs = AdaptiveContextStabilizer::new(100.0, 500.0, 100.0, 500.0);
        acs.record_keystroke(1000.0);
        // Gap = 200ms
        // ratio = (200 - 100) / (500 - 100) = 100/400 = 0.25
        // window = 100 + 0.25 * 400 = 200
        acs.record_keystroke(1200.0);
        assert!((acs.current_window_ms() - 200.0).abs() < 1e-9);
    }

    #[test]
    fn test_three_quarter_interpolation() {
        let mut acs = AdaptiveContextStabilizer::new(100.0, 500.0, 100.0, 500.0);
        acs.record_keystroke(1000.0);
        // Gap = 400ms
        // ratio = (400 - 100) / (500 - 100) = 300/400 = 0.75
        // window = 100 + 0.75 * 400 = 400
        acs.record_keystroke(1400.0);
        assert!((acs.current_window_ms() - 400.0).abs() < 1e-9);
    }

    #[test]
    fn test_full_context_fields() {
        let ctx = FullContext::default();
        assert_eq!(ctx.stable, StableContext::default());
        assert_eq!(ctx.volatile, VolatileContext::default());
        assert!(!ctx.is_within_stability_window);
    }

    #[test]
    fn test_volatile_context_always_fresh() {
        let mut cs = ContextStabilizer::new(300.0);

        let ctx1 = cs.get_context("f.py", 10, 5, "foo", 1000.0, None);
        assert_eq!(ctx1.volatile.line, 10);
        assert_eq!(ctx1.volatile.column, 5);
        assert_eq!(ctx1.volatile.current_token, "foo");

        // Within window, volatile still updates
        let ctx2 = cs.get_context("f.py", 20, 8, "bar", 1100.0, None);
        assert_eq!(ctx2.volatile.line, 20);
        assert_eq!(ctx2.volatile.column, 8);
        assert_eq!(ctx2.volatile.current_token, "bar");
    }
}
