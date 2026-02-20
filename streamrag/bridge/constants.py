"""Constants used throughout the bridge module."""

# Memory management
# 2GB default: balances large codebase capacity with typical dev machine constraints
DEFAULT_MEMORY_LIMIT_MB: int = 2048
# Trigger warning at 90% to allow graceful degradation before hard limit
MEMORY_WARNING_THRESHOLD: float = 0.9

# Batch processing (same value serves both purposes for simplicity)
BATCH_SIZE_DEFAULT: int = 100  # Files per batch for incremental processing
BATCH_SIZE_GC_TRIGGER: int = BATCH_SIZE_DEFAULT  # Trigger GC to prevent memory buildup

# Complexity limits (for monitoring/warnings only - NOT enforced)
# When exceeded: logged as warning, included in metrics, but processing continues
# 10 = industry standard for "needs refactoring" per McCabe's original research
MAX_FUNCTION_COMPLEXITY: int = 10
# 3 levels = readable without scrolling; deeper nesting logged but still processed
MAX_NESTING_DEPTH: int = 3

# Edge resolution
# After 3 retries, unresolved edges marked as external/skipped to prevent infinite loops
MAX_PENDING_EDGE_RETRIES: int = 3
