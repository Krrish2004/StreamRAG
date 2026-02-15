//! Adaptive debouncer with tier-based keystroke classification.
//!
//! Port of `streamrag/v2/debouncer.py`.
//!
//! The debouncer classifies keystrokes into tiers based on syntactic analysis.
//! It tracks bracket depth, string state, and timing to determine when a batch
//! of keystrokes represents a meaningful semantic change.

use std::collections::{HashMap, VecDeque};

/// Debounce tiers from lowest to highest priority.
#[derive(Debug, Clone, Copy, PartialEq, Eq, PartialOrd, Ord, Hash)]
pub enum DebounceTier {
    /// Just accumulate, no action.
    BufferOnly = -1,
    /// Unused.
    Character = 0,
    /// Structural char typed (50ms threshold).
    Token = 1,
    /// Complete statement detected (200ms threshold).
    Statement = 2,
    /// Long pause or save (500ms threshold).
    Semantic = 3,
}

impl DebounceTier {
    /// Return the name of the tier as a string.
    pub fn as_str(&self) -> &'static str {
        match self {
            DebounceTier::BufferOnly => "BUFFER_ONLY",
            DebounceTier::Character => "CHARACTER",
            DebounceTier::Token => "TOKEN",
            DebounceTier::Statement => "STATEMENT",
            DebounceTier::Semantic => "SEMANTIC",
        }
    }

    /// All tier variants for iteration.
    pub fn all() -> &'static [DebounceTier] {
        &[
            DebounceTier::BufferOnly,
            DebounceTier::Character,
            DebounceTier::Token,
            DebounceTier::Statement,
            DebounceTier::Semantic,
        ]
    }
}

/// Tier thresholds in milliseconds.
pub fn tier_threshold(tier: DebounceTier) -> f64 {
    match tier {
        DebounceTier::Token => 50.0,
        DebounceTier::Statement => 200.0,
        DebounceTier::Semantic => 500.0,
        _ => 0.0,
    }
}

/// Characters that indicate structural code elements.
fn is_structural_char(c: char) -> bool {
    matches!(c, ':' | '(' | ')' | '[' | ']' | '{' | '}' | '=' | ',' | ';')
}

fn is_opening_bracket(c: char) -> bool {
    matches!(c, '(' | '[' | '{')
}

fn is_closing_bracket(c: char) -> bool {
    matches!(c, ')' | ']' | '}')
}

fn is_string_char(c: char) -> bool {
    matches!(c, '\'' | '"')
}

/// Characters at end of line that indicate a continuation (line not complete).
fn is_continuation_ending(c: char) -> bool {
    matches!(c, '\\' | ',' | '(' | '[' | '{')
}

/// Classifies keystrokes into debounce tiers.
///
/// Tier determination logic (highest priority first):
/// 1. Gap > 500ms -> SEMANTIC
/// 2. Closing bracket at depth==0 -> STATEMENT
/// 3. ':' outside string -> STATEMENT
/// 4. Other structural char -> TOKEN
/// 5. Newline after non-empty line not ending with continuation -> STATEMENT
/// 6. Newline otherwise -> TOKEN
/// 7. Gap > 200ms -> STATEMENT
/// 8. Gap > 50ms -> TOKEN
/// 9. Default -> BUFFER_ONLY
pub struct AdaptiveDebouncer {
    buffer: VecDeque<char>,
    max_buffer_size: usize,
    bracket_depth: i32,
    in_string: bool,
    string_char: Option<char>,
    last_char_time: Option<f64>,
    prev_char: Option<char>,
    current_line: String,

    // Stats
    pub total_keystrokes: u64,
    pub tier_triggers: HashMap<DebounceTier, u64>,
    pub batches_emitted: u64,
}

impl AdaptiveDebouncer {
    /// Create a new debouncer with the given maximum buffer size.
    pub fn new(max_buffer_size: usize) -> Self {
        let mut tier_triggers = HashMap::new();
        for tier in DebounceTier::all() {
            tier_triggers.insert(*tier, 0);
        }

        Self {
            buffer: VecDeque::with_capacity(max_buffer_size),
            max_buffer_size,
            bracket_depth: 0,
            in_string: false,
            string_char: None,
            last_char_time: None,
            prev_char: None,
            current_line: String::new(),
            total_keystrokes: 0,
            tier_triggers,
            batches_emitted: 0,
        }
    }

    /// Process a keystroke and return its tier classification.
    pub fn process_keystroke(&mut self, ch: char, timestamp_ms: f64) -> DebounceTier {
        self.total_keystrokes += 1;
        let gap_ms = match self.last_char_time {
            Some(last) => timestamp_ms - last,
            None => 0.0,
        };
        self.last_char_time = Some(timestamp_ms);

        // Track string state, skipping escaped quotes (e.g., \")
        let is_escaped = self.prev_char == Some('\\');
        if is_string_char(ch) && !is_escaped {
            if !self.in_string {
                self.in_string = true;
                self.string_char = Some(ch);
            } else if self.string_char == Some(ch) {
                self.in_string = false;
                self.string_char = None;
            }
        }

        // Save pre-decrement bracket depth for determine_tier Rule 2
        let pre_bracket_depth = self.bracket_depth;

        // Track bracket depth (only outside strings)
        if !self.in_string {
            if is_opening_bracket(ch) {
                self.bracket_depth += 1;
            } else if is_closing_bracket(ch) {
                self.bracket_depth = (self.bracket_depth - 1).max(0);
            }
        }

        // Buffer the character
        self.buffer.push_back(ch);
        let force_flush = self.buffer.len() >= self.max_buffer_size;

        // If buffer exceeded max, trim from the front (mimics Python deque maxlen)
        while self.buffer.len() > self.max_buffer_size {
            self.buffer.pop_front();
        }

        // Determine tier, passing pre-decrement bracket depth for Rule 2
        let mut tier = self.determine_tier(ch, gap_ms, pre_bracket_depth);

        // Track newlines for line tracking
        if ch == '\n' {
            self.current_line.clear();
        } else {
            self.current_line.push(ch);
        }

        if force_flush && tier == DebounceTier::BufferOnly {
            tier = DebounceTier::Token;
        }

        *self.tier_triggers.entry(tier).or_insert(0) += 1;

        self.prev_char = Some(ch);
        tier
    }

    /// Apply the 9-rule tier determination logic.
    ///
    /// `pre_bracket_depth` is the bracket depth *before* the current character
    /// was processed, used by Rule 2 to correctly detect the closing bracket
    /// that transitions depth from 1 to 0 (not unmatched brackets at 0).
    fn determine_tier(&self, ch: char, gap_ms: f64, pre_bracket_depth: i32) -> DebounceTier {
        // Rule 1: Long gap -> SEMANTIC
        if gap_ms > tier_threshold(DebounceTier::Semantic) {
            return DebounceTier::Semantic;
        }

        if !self.in_string {
            // Rule 2: Closing bracket that brings depth from >0 to 0 -> STATEMENT.
            // Uses pre_bracket_depth to avoid false positives from unmatched
            // closing brackets at depth 0.
            if is_closing_bracket(ch) && pre_bracket_depth == 1 {
                return DebounceTier::Statement;
            }

            // Rule 3: Colon outside string -> STATEMENT
            if ch == ':' {
                return DebounceTier::Statement;
            }

            // Rule 4: Other structural char -> TOKEN
            if is_structural_char(ch) {
                return DebounceTier::Token;
            }
        }

        // Rule 5 & 6: Newline handling
        if ch == '\n' {
            let line = self.current_line.trim_end();
            if !line.is_empty()
                && !line
                    .chars()
                    .last()
                    .map(is_continuation_ending)
                    .unwrap_or(false)
            {
                return DebounceTier::Statement; // Rule 5
            }
            return DebounceTier::Token; // Rule 6
        }

        // Rule 7: Medium gap -> STATEMENT
        if gap_ms > tier_threshold(DebounceTier::Statement) {
            return DebounceTier::Statement;
        }

        // Rule 8: Short gap -> TOKEN
        if gap_ms > tier_threshold(DebounceTier::Token) {
            return DebounceTier::Token;
        }

        // Rule 9: Default -> BUFFER_ONLY
        DebounceTier::BufferOnly
    }

    /// Return buffered content and clear the buffer.
    pub fn flush(&mut self) -> String {
        let content: String = self.buffer.iter().collect();
        self.buffer.clear();
        self.batches_emitted += 1;
        content
    }

    /// Return buffered content without clearing.
    pub fn peek(&self) -> String {
        self.buffer.iter().collect()
    }

    /// Current buffer size.
    pub fn buffer_size(&self) -> usize {
        self.buffer.len()
    }

    /// Fraction of keystrokes that triggered >= STATEMENT tier.
    pub fn semantic_update_rate(&self) -> f64 {
        if self.total_keystrokes == 0 {
            return 0.0;
        }
        let semantic = self
            .tier_triggers
            .get(&DebounceTier::Statement)
            .copied()
            .unwrap_or(0)
            + self
                .tier_triggers
                .get(&DebounceTier::Semantic)
                .copied()
                .unwrap_or(0);
        semantic as f64 / self.total_keystrokes as f64
    }

    /// Return stats as a structured map.
    pub fn get_stats(&self) -> HashMap<String, serde_json::Value> {
        let mut stats = HashMap::new();
        stats.insert(
            "total_keystrokes".to_string(),
            serde_json::Value::from(self.total_keystrokes),
        );

        let tier_map: serde_json::Map<String, serde_json::Value> = self
            .tier_triggers
            .iter()
            .map(|(t, c)| (t.as_str().to_string(), serde_json::Value::from(*c)))
            .collect();
        stats.insert(
            "tier_triggers".to_string(),
            serde_json::Value::Object(tier_map),
        );

        stats.insert(
            "batches_emitted".to_string(),
            serde_json::Value::from(self.batches_emitted),
        );
        stats.insert(
            "semantic_update_rate".to_string(),
            serde_json::Value::from(self.semantic_update_rate()),
        );
        stats.insert(
            "buffer_size".to_string(),
            serde_json::Value::from(self.buffer_size()),
        );
        stats.insert(
            "bracket_depth".to_string(),
            serde_json::Value::from(self.bracket_depth),
        );
        stats.insert(
            "in_string".to_string(),
            serde_json::Value::from(self.in_string),
        );

        stats
    }
}

impl Default for AdaptiveDebouncer {
    fn default() -> Self {
        Self::new(1000)
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_default_construction() {
        let d = AdaptiveDebouncer::default();
        assert_eq!(d.total_keystrokes, 0);
        assert_eq!(d.batches_emitted, 0);
        assert_eq!(d.buffer_size(), 0);
        assert_eq!(d.max_buffer_size, 1000);
        assert!(!d.in_string);
        assert_eq!(d.bracket_depth, 0);
    }

    #[test]
    fn test_first_keystroke_is_buffer_only() {
        let mut d = AdaptiveDebouncer::default();
        // First keystroke has gap_ms = 0, regular char => BUFFER_ONLY
        let tier = d.process_keystroke('a', 1000.0);
        assert_eq!(tier, DebounceTier::BufferOnly);
        assert_eq!(d.total_keystrokes, 1);
        assert_eq!(d.buffer_size(), 1);
    }

    #[test]
    fn test_rapid_typing_buffer_only() {
        let mut d = AdaptiveDebouncer::default();
        // Typing 'h', 'e', 'l', 'l', 'o' rapidly (10ms gaps)
        let chars = ['h', 'e', 'l', 'l', 'o'];
        for (i, &ch) in chars.iter().enumerate() {
            let tier = d.process_keystroke(ch, 1000.0 + i as f64 * 10.0);
            assert_eq!(tier, DebounceTier::BufferOnly);
        }
        assert_eq!(d.peek(), "hello");
        assert_eq!(d.buffer_size(), 5);
    }

    #[test]
    fn test_semantic_tier_on_long_gap() {
        let mut d = AdaptiveDebouncer::default();
        d.process_keystroke('a', 1000.0);
        // Gap > 500ms => SEMANTIC
        let tier = d.process_keystroke('b', 1600.0);
        assert_eq!(tier, DebounceTier::Semantic);
    }

    #[test]
    fn test_statement_tier_on_medium_gap() {
        let mut d = AdaptiveDebouncer::default();
        d.process_keystroke('a', 1000.0);
        // Gap > 200ms but <= 500ms => STATEMENT
        let tier = d.process_keystroke('b', 1250.0);
        assert_eq!(tier, DebounceTier::Statement);
    }

    #[test]
    fn test_token_tier_on_short_gap() {
        let mut d = AdaptiveDebouncer::default();
        d.process_keystroke('a', 1000.0);
        // Gap > 50ms but <= 200ms => TOKEN
        let tier = d.process_keystroke('b', 1100.0);
        assert_eq!(tier, DebounceTier::Token);
    }

    #[test]
    fn test_colon_outside_string_is_statement() {
        let mut d = AdaptiveDebouncer::default();
        d.process_keystroke('d', 1000.0);
        d.process_keystroke('e', 1010.0);
        d.process_keystroke('f', 1020.0);
        // ':' outside string => STATEMENT (rule 3)
        let tier = d.process_keystroke(':', 1030.0);
        assert_eq!(tier, DebounceTier::Statement);
    }

    #[test]
    fn test_colon_inside_string_not_statement() {
        let mut d = AdaptiveDebouncer::default();
        // Enter a string with '
        d.process_keystroke('\'', 1000.0);
        // ':' inside string should NOT trigger STATEMENT
        let tier = d.process_keystroke(':', 1010.0);
        // Inside a string, structural char rules are skipped.
        // gap_ms = 10 which is <= 50, so BUFFER_ONLY
        assert_eq!(tier, DebounceTier::BufferOnly);
    }

    #[test]
    fn test_closing_bracket_at_depth_zero() {
        let mut d = AdaptiveDebouncer::default();
        // Opening bracket increments depth to 1
        d.process_keystroke('(', 1000.0);
        assert_eq!(d.bracket_depth, 1);
        // Closing bracket decrements depth to 0 -> STATEMENT (rule 2)
        let tier = d.process_keystroke(')', 1010.0);
        assert_eq!(tier, DebounceTier::Statement);
        assert_eq!(d.bracket_depth, 0);
    }

    #[test]
    fn test_closing_bracket_at_nonzero_depth() {
        let mut d = AdaptiveDebouncer::default();
        // Two opening brackets: depth goes to 2
        d.process_keystroke('(', 1000.0);
        d.process_keystroke('(', 1010.0);
        assert_eq!(d.bracket_depth, 2);
        // Closing bracket: depth goes to 1, not 0. Other structural char -> TOKEN (rule 4)
        let tier = d.process_keystroke(')', 1020.0);
        assert_eq!(tier, DebounceTier::Token);
        assert_eq!(d.bracket_depth, 1);
    }

    #[test]
    fn test_structural_char_is_token() {
        let mut d = AdaptiveDebouncer::default();
        // '=' is structural but not colon or bracket => TOKEN (rule 4)
        let tier = d.process_keystroke('=', 1000.0);
        assert_eq!(tier, DebounceTier::Token);
    }

    #[test]
    fn test_newline_after_complete_line_is_statement() {
        let mut d = AdaptiveDebouncer::default();
        // Type 'x = 1' then newline
        for (i, ch) in "x = 1".chars().enumerate() {
            d.process_keystroke(ch, 1000.0 + i as f64 * 5.0);
        }
        // current_line is "x = 1", not ending with continuation char
        let tier = d.process_keystroke('\n', 1030.0);
        assert_eq!(tier, DebounceTier::Statement);
    }

    #[test]
    fn test_newline_after_continuation_is_token() {
        let mut d = AdaptiveDebouncer::default();
        // Type 'x = (' then newline -- line ends with '(' which is continuation
        for (i, ch) in "x = (".chars().enumerate() {
            d.process_keystroke(ch, 1000.0 + i as f64 * 5.0);
        }
        let tier = d.process_keystroke('\n', 1030.0);
        assert_eq!(tier, DebounceTier::Token);
    }

    #[test]
    fn test_newline_on_empty_line_is_token() {
        let mut d = AdaptiveDebouncer::default();
        // First char is newline, current_line is empty
        let tier = d.process_keystroke('\n', 1000.0);
        assert_eq!(tier, DebounceTier::Token);
    }

    #[test]
    fn test_flush_returns_and_clears_buffer() {
        let mut d = AdaptiveDebouncer::default();
        d.process_keystroke('a', 1000.0);
        d.process_keystroke('b', 1010.0);
        d.process_keystroke('c', 1020.0);

        let content = d.flush();
        assert_eq!(content, "abc");
        assert_eq!(d.buffer_size(), 0);
        assert_eq!(d.batches_emitted, 1);
    }

    #[test]
    fn test_peek_does_not_clear() {
        let mut d = AdaptiveDebouncer::default();
        d.process_keystroke('x', 1000.0);
        assert_eq!(d.peek(), "x");
        assert_eq!(d.buffer_size(), 1);
    }

    #[test]
    fn test_buffer_max_size_force_flush() {
        let mut d = AdaptiveDebouncer::new(5);
        // Fill buffer exactly to max
        for i in 0..4 {
            let tier = d.process_keystroke('a', 1000.0 + i as f64 * 5.0);
            assert_eq!(tier, DebounceTier::BufferOnly);
        }
        // 5th char fills it to max, BUFFER_ONLY gets upgraded to TOKEN
        let tier = d.process_keystroke('a', 1025.0);
        assert_eq!(tier, DebounceTier::Token);
    }

    #[test]
    fn test_string_tracking() {
        let mut d = AdaptiveDebouncer::default();
        assert!(!d.in_string);

        // Enter string
        d.process_keystroke('"', 1000.0);
        assert!(d.in_string);
        assert_eq!(d.string_char, Some('"'));

        // Inside string
        d.process_keystroke('h', 1010.0);
        assert!(d.in_string);

        // Exit string
        d.process_keystroke('"', 1020.0);
        assert!(!d.in_string);
        assert_eq!(d.string_char, None);
    }

    #[test]
    fn test_brackets_not_tracked_inside_strings() {
        let mut d = AdaptiveDebouncer::default();
        // Enter string
        d.process_keystroke('"', 1000.0);
        // '(' inside string should NOT change bracket depth
        d.process_keystroke('(', 1010.0);
        assert_eq!(d.bracket_depth, 0);
        // Exit string
        d.process_keystroke('"', 1020.0);
        // '(' outside string SHOULD change bracket depth
        d.process_keystroke('(', 1030.0);
        assert_eq!(d.bracket_depth, 1);
    }

    #[test]
    fn test_bracket_depth_never_negative() {
        let mut d = AdaptiveDebouncer::default();
        // Closing bracket without opening should not go below 0
        d.process_keystroke(')', 1000.0);
        assert_eq!(d.bracket_depth, 0);
    }

    #[test]
    fn test_semantic_update_rate() {
        let mut d = AdaptiveDebouncer::default();
        assert_eq!(d.semantic_update_rate(), 0.0);

        // 3 keystrokes: 1 BUFFER_ONLY, 1 STATEMENT (colon), 1 BUFFER_ONLY
        d.process_keystroke('a', 1000.0); // BUFFER_ONLY
        d.process_keystroke(':', 1010.0); // STATEMENT
        d.process_keystroke('b', 1020.0); // BUFFER_ONLY

        // 1 STATEMENT out of 3 total
        let rate = d.semantic_update_rate();
        assert!((rate - 1.0 / 3.0).abs() < 1e-9);
    }

    #[test]
    fn test_get_stats() {
        let mut d = AdaptiveDebouncer::default();
        d.process_keystroke('a', 1000.0);
        d.process_keystroke(':', 1010.0);

        let stats = d.get_stats();
        assert_eq!(stats["total_keystrokes"], serde_json::Value::from(2u64));
        assert_eq!(stats["buffer_size"], serde_json::Value::from(2usize));
        assert_eq!(stats["bracket_depth"], serde_json::Value::from(0));
        assert_eq!(stats["in_string"], serde_json::Value::from(false));
    }

    #[test]
    fn test_tier_ordering() {
        assert!(DebounceTier::BufferOnly < DebounceTier::Character);
        assert!(DebounceTier::Character < DebounceTier::Token);
        assert!(DebounceTier::Token < DebounceTier::Statement);
        assert!(DebounceTier::Statement < DebounceTier::Semantic);
    }

    #[test]
    fn test_tier_as_str() {
        assert_eq!(DebounceTier::BufferOnly.as_str(), "BUFFER_ONLY");
        assert_eq!(DebounceTier::Character.as_str(), "CHARACTER");
        assert_eq!(DebounceTier::Token.as_str(), "TOKEN");
        assert_eq!(DebounceTier::Statement.as_str(), "STATEMENT");
        assert_eq!(DebounceTier::Semantic.as_str(), "SEMANTIC");
    }

    #[test]
    fn test_multiple_flushes() {
        let mut d = AdaptiveDebouncer::default();
        d.process_keystroke('a', 1000.0);
        let first = d.flush();
        assert_eq!(first, "a");
        assert_eq!(d.batches_emitted, 1);

        d.process_keystroke('b', 2000.0);
        let second = d.flush();
        assert_eq!(second, "b");
        assert_eq!(d.batches_emitted, 2);
    }

    #[test]
    fn test_current_line_tracking_across_newlines() {
        let mut d = AdaptiveDebouncer::default();
        // Type "abc\ndef"
        d.process_keystroke('a', 1000.0);
        d.process_keystroke('b', 1005.0);
        d.process_keystroke('c', 1010.0);
        d.process_keystroke('\n', 1015.0);
        // After newline, current_line should be cleared
        d.process_keystroke('d', 1020.0);
        d.process_keystroke('e', 1025.0);
        d.process_keystroke('f', 1030.0);

        assert_eq!(d.current_line, "def");
    }

    #[test]
    fn test_semantic_gap_overrides_structural() {
        let mut d = AdaptiveDebouncer::default();
        d.process_keystroke('a', 1000.0);
        // Even though ':' would be STATEMENT, gap > 500ms -> SEMANTIC takes priority (rule 1)
        let tier = d.process_keystroke(':', 1600.0);
        assert_eq!(tier, DebounceTier::Semantic);
    }

    #[test]
    fn test_newline_after_backslash_continuation() {
        let mut d = AdaptiveDebouncer::default();
        // "x = \\" then newline -- trailing backslash means continuation
        for (i, ch) in "x = \\".chars().enumerate() {
            d.process_keystroke(ch, 1000.0 + i as f64 * 5.0);
        }
        let tier = d.process_keystroke('\n', 1030.0);
        assert_eq!(tier, DebounceTier::Token);
    }

    #[test]
    fn test_newline_after_comma_continuation() {
        let mut d = AdaptiveDebouncer::default();
        for (i, ch) in "x,".chars().enumerate() {
            d.process_keystroke(ch, 1000.0 + i as f64 * 5.0);
        }
        let tier = d.process_keystroke('\n', 1020.0);
        assert_eq!(tier, DebounceTier::Token);
    }

    #[test]
    fn test_mixed_bracket_and_string_scenario() {
        let mut d = AdaptiveDebouncer::default();
        // f("hello")
        d.process_keystroke('f', 1000.0);
        d.process_keystroke('(', 1005.0); // bracket depth -> 1
        assert_eq!(d.bracket_depth, 1);

        d.process_keystroke('"', 1010.0); // enter string
        assert!(d.in_string);

        d.process_keystroke(')', 1015.0); // inside string, should not affect depth
        assert_eq!(d.bracket_depth, 1);

        d.process_keystroke('"', 1020.0); // exit string
        assert!(!d.in_string);

        let tier = d.process_keystroke(')', 1025.0); // bracket depth 1 -> 0, STATEMENT
        assert_eq!(d.bracket_depth, 0);
        assert_eq!(tier, DebounceTier::Statement);
    }
}
