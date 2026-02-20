# StreamRAG Production-Grade Code Quality Design

**Date:** 2026-02-20

## Goal

Transform StreamRAG codebase from MVP to production-grade commercial quality through comprehensive refactoring, modernization, and documentation.

## Quality Targets

- **Max function complexity:** 10 branches (currently 33 functions exceed)
- **Max file size:** 500 lines (currently 7 files exceed)
- **Docstring coverage:** 100% (currently 59% functions, 90% classes)
- **Max nesting depth:** 3 levels (currently 1110 violations)
- **Modernization:** Python 3.10+ features (match statements, dataclasses)

## Current State Analysis

### Codebase Metrics
- 47 Python files, 13,164 lines of code
- 533 functions, 77 classes
- 1048 tests, 16,513 lines of test code (1.25:1 ratio)

### Strong Areas
- ✅ Zero bare except clauses
- ✅ Zero generic exception catches
- ✅ 92% type hint coverage
- ✅ Excellent test coverage

### Critical Issues
1. **Error Type Adoption:** 0 files using new StreamRAGError hierarchy
2. **Documentation:** 217 functions missing docstrings
3. **Complexity:** 33 functions >10 branches (worst: 60 branches)
4. **Large Files:** 7 files >500 lines (bridge.py: 1738 lines)
5. **Deep Nesting:** 1110 violations (>4 indent levels)
6. **Magic Numbers:** 288 occurrences

## Architecture Overview

### Current Structure
```
streamrag/
├── bridge.py (1738 lines - CORE, needs split)
├── daemon.py (1052 lines - needs split)
├── languages/
│   ├── react_ast.py (934 lines - needs split)
│   └── rust_ast.py (922 lines - needs split)
└── ... (40 smaller files)
```

### Target Structure

**Split bridge.py into focused modules:**
```
streamrag/
├── bridge/
│   ├── __init__.py (public API: DeltaGraphBridge)
│   ├── processor.py (process_change, batching, memory)
│   ├── node_finder.py (_find_target_node + helpers, <200 lines)
│   ├── edge_resolver.py (_resolve_pending_edges, <200 lines)
│   ├── edge_creator.py (_create_first_pass_edges, <200 lines)
│   └── external_detector.py (_is_external_name, filters)
```

**Architectural Principles:**
1. Single Responsibility: Each module handles one aspect
2. Clear Dependencies: No circular imports
3. Backward Compatibility: Public API unchanged
4. Testability: Independent unit tests per module

## Refactoring Strategy

### Complexity Reduction Tactics

**1. Extract Conditional Chains (Strategy Pattern)**
- Replace 60-branch _find_target_node_impl with strategy pattern
- Each strategy <5 branches
- Strategies: BuiltinStrategy, StdlibStrategy, LocalStrategy

**2. Guard Clauses**
- Replace nested ifs with early returns
- Reduce nesting depth from 4+ to max 3 levels

**3. Extract Helper Methods**
- Convert complex conditionals to named methods
- Improves readability and testability

**4. Named Constants**
- Replace all 288 magic numbers with named constants
- Document why each value was chosen

**5. Python 3.10+ Match Statements**
- Replace long if-elif chains with match
- Clearer intent, better performance

### Nesting Depth Reduction
- Convert nested loops to comprehensions
- Extract inner loops to helper methods
- Use lookup tables instead of nested conditionals

## Documentation Standards

### Function Docstrings
```python
def function_name(param1: Type1, param2: Type2) -> ReturnType:
    """One-line summary.

    Detailed description if needed (2-3 sentences max).

    Args:
        param1: Description of param1
        param2: Description of param2

    Returns:
        Description of return value

    Raises:
        ErrorType: When this error occurs
    """
```

### Class Docstrings
```python
class ClassName:
    """One-line summary.

    Detailed description of class purpose and usage.

    Attributes:
        attr1: Description
        attr2: Description
    """
```

### Module Docstrings
- Every module starts with """Module purpose."""
- Include usage examples for complex modules

## Modernization Approach

### Python 3.10+ Features

**1. Structural Pattern Matching**
```python
match node_type:
    case "function":
        return self._process_function(node)
    case "class":
        return self._process_class(node)
```

**2. Dataclasses for Data Models**
```python
from dataclasses import dataclass

@dataclass
class NodeContext:
    """Context for node resolution."""
    file_path: str
    scope: str
    imports: dict[str, str]
```

**3. Type Hints with | operator**
```python
def find_node(name: str) -> Node | None:
    """Find node by name."""
```

**4. PEP 604 Union Types**
```python
Result = Success | Failure
```

## Testing Strategy

### Test Coverage Maintenance
- Run full test suite after each refactoring
- Must maintain 1048/1048 passing tests
- Add tests for new helper methods/modules

### Refactoring Safety
1. **Extract Method:** Write test for extracted logic first
2. **Split File:** Verify all imports still work
3. **Rename:** Use IDE refactoring or grep-based verification
4. **Move Code:** Update all import statements

### Regression Prevention
- Run `pytest tests/ -x -q` after each commit
- Deploy to plugin directory after each file completion
- Test end-to-end with real codebases

## Implementation Phases

### Phase 1: Critical - bridge.py Refactoring (Week 1)

**Priority:** Highest impact, most complex

**Tasks:**
1. Create bridge/ package structure
2. Extract node_finder.py from _find_target_node_impl
3. Extract edge_resolver.py from _resolve_pending_edges
4. Extract edge_creator.py from _create_first_pass_edges
5. Extract external_detector.py from _is_external_name
6. Create processor.py with DeltaGraphBridge
7. Update __init__.py for backward compatibility
8. Add all missing docstrings (2 functions)
9. Migrate to StreamRAGError types
10. Extract magic numbers to constants
11. Add structured logging
12. Modernize with dataclasses/match
13. Verify all 1048 tests pass
14. Deploy to plugin directory

**Success Criteria:**
- bridge.py → 5 files, each <200 lines
- All functions <10 branches
- 100% docstring coverage
- All tests passing

### Phase 2: High Impact - Large Language Files (Week 2)

**Files:** daemon.py (1052 lines), react_ast.py (934 lines), rust_ast.py (922 lines)

**Tasks per file:**
1. Split into focused modules (<500 lines each)
2. Refactor complex functions (<10 branches)
3. Add missing docstrings
4. Fix nesting violations
5. Migrate to StreamRAGError types
6. Extract magic numbers
7. Modernize with Python 3.10+
8. Verify tests pass

### Phase 3: Medium Impact - Core Files (Week 3)

**Files:** graph.py (665 lines), formatting.py (652 lines), extractor.py (550 lines)

**Tasks per file:**
1. Review for split opportunities (may stay as-is if focused)
2. Refactor complex functions
3. Add missing docstrings
4. Fix nesting violations
5. Modernize with dataclasses
6. Verify tests pass

### Phase 4: Polish - Remaining Files (Week 4)

**Files:** 40 remaining files (<500 lines each)

**Tasks:**
1. Add missing docstrings (bulk pass)
2. Fix minor nesting violations
3. Extract magic numbers
4. Quick complexity review
5. Modernize where beneficial
6. Final test verification

## Migration Guide

### For Users
- No breaking changes
- All imports remain the same
- `from streamrag.bridge import DeltaGraphBridge` still works

### For Contributors
- New module structure documented in CONTRIBUTING.md
- Complexity limits enforced in CI
- Pre-commit hooks for docstring validation

## Success Metrics

### Before
- 533 functions, 217 missing docstrings (59% coverage)
- 33 functions >10 branches
- 7 files >500 lines
- 1110 nesting violations
- 288 magic numbers

### After
- 533+ functions, 0 missing docstrings (100% coverage)
- 0 functions >10 branches
- 0 files >500 lines
- 0 nesting violations >3 levels
- 0 unexplained magic numbers
- Modern Python 3.10+ features throughout
- Structured logging in all modules
- StreamRAGError types used consistently

## Timeline

- **Week 1:** bridge.py refactoring (critical path)
- **Week 2:** daemon.py, react_ast.py, rust_ast.py
- **Week 3:** graph.py, formatting.py, extractor.py
- **Week 4:** 40 remaining files + polish

**Total:** 4 weeks for complete production-grade transformation
