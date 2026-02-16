# StreamRAG React Language Extractor Design

**Date:** 2026-02-15
**Status:** Draft
**Scope:** React-specific language extractor extending TypeScript/JavaScript extractors

## Goal

Add a dedicated React extractor that captures React-specific semantics the generic TypeScript and JavaScript extractors miss. The existing TS/JS extractors handle basic JSX component usage (`<Header />` → call edge) and React imports, but they have no awareness of:

- **React API wrappers** — `React.memo(Component)`, `React.forwardRef(...)`, `React.lazy(...)`, `createContext(...)` produce components/objects that need proper entity extraction
- **Custom hooks** — `useAuth()`, `useLocalStorage()` are function declarations starting with `use` that represent a distinct React abstraction; the graph should tag them
- **Component classification** — distinguishing function components, class components, and HOCs from regular functions/classes
- **Props type linking** — connecting a component to its Props interface/type alias for richer graph edges
- **React-specific builtins** — standard hooks (`useState`, `useEffect`, etc.) should be filtered as builtins rather than generating false call edges

The React extractor extends `TypeScriptExtractor`, adds React-specific regex patterns and post-processing, and claims `.tsx`/`.jsx` files with higher priority than the generic TS/JS extractors.

## Decisions

- **Architecture:** Subclass of `TypeScriptExtractor` (not a parallel extractor)
- **File ownership:** React claims `.tsx` and `.jsx`; generic TS keeps `.ts`, generic JS keeps `.js`/`.mjs`/`.cjs`
- **Registry priority:** React registers *before* TS/JS so the extension cache maps `.tsx`/`.jsx` to React first
- **New builtins:** 4 new frozen sets in `builtins.py`: `REACT_HOOKS`, `REACT_BUILTINS`, `REACT_COMMON_METHODS`, `REACT_TYPE_BUILTINS`
- **Post-processing:** Runs after the base `extract()` pipeline to add React metadata
- **Backward compatible:** All existing TS/JS tests continue to pass; React-specific tests are additive

---

## Architecture

```
LanguageExtractor (ABC)
  └── RegexExtractor (regex_base.py)
        └── TypeScriptExtractor (typescript.py)
              ├── JavaScriptExtractor (javascript.py)  ← unchanged
              └── ReactExtractor (react.py)            ← NEW
```

The React extractor inherits all TypeScript patterns (functions, arrows, classes, interfaces, enums, type aliases, methods, imports) and adds:

1. **6 new declaration patterns** for React API wrappers
2. **4 new builtin sets** for React-specific filtering
3. **Post-processing pipeline** for custom hook detection, component classification, and props linking
4. **Override of `_get_builtin_names()`** and `_get_common_methods()`** to include React sets

---

## New Regex Patterns

### Pattern 1: `React.memo` wrapper

Captures: `const MemoizedComponent = React.memo(BaseComponent)` or `export default memo(Component)`

```python
_REACT_MEMO_PATTERN = re.compile(
    r'(?:export\s+)?(?:default\s+)?(?:const|let|var)\s+'
    r'(?P<name>[A-Za-z_$]\w*)\s*=\s*'
    r'(?:React\.)?memo\s*\(',
    re.MULTILINE,
)
```

Entity type: `function` (components are functions in the graph)
Extracted: name of the wrapper variable, calls includes the wrapped component

### Pattern 2: `React.forwardRef` wrapper

Captures: `const Input = React.forwardRef<HTMLInputElement, Props>((props, ref) => ...)`

```python
_REACT_FORWARD_REF_PATTERN = re.compile(
    r'(?:export\s+)?(?:default\s+)?(?:const|let|var)\s+'
    r'(?P<name>[A-Za-z_$]\w*)\s*=\s*'
    r'(?:React\.)?forwardRef\s*(?:<[^>]*>)?\s*\(',
    re.MULTILINE,
)
```

Entity type: `function`
Extracted: name, body calls, ref forwarding target

### Pattern 3: `React.lazy` wrapper

Captures: `const LazyDashboard = React.lazy(() => import('./Dashboard'))`

```python
_REACT_LAZY_PATTERN = re.compile(
    r'(?:export\s+)?(?:const|let|var)\s+'
    r'(?P<name>[A-Za-z_$]\w*)\s*=\s*'
    r'(?:React\.)?lazy\s*\(',
    re.MULTILINE,
)
```

Entity type: `variable`
Post-processing: extract dynamic import path from body to create an import-like edge

### Pattern 4: `createContext`

Captures: `const ThemeContext = createContext<Theme>(defaultTheme)` or `React.createContext(...)`

```python
_CREATE_CONTEXT_PATTERN = re.compile(
    r'(?:export\s+)?(?:const|let|var)\s+'
    r'(?P<name>[A-Za-z_$]\w*)\s*=\s*'
    r'(?:React\.)?createContext\s*(?:<[^>]*>)?\s*\(',
    re.MULTILINE,
)
```

Entity type: `variable`
Post-processing: tag entity with `context_provider: true` metadata (stored in decorators list as `"createContext"`)

### Pattern 5: Higher-Order Component (HOC)

Captures: `const withAuth = (Component) => ...` or `function withRouter(Component) { ... }`

```python
_HOC_ARROW_PATTERN = re.compile(
    r'(?:export\s+)?(?:const|let|var)\s+'
    r'(?P<name>with[A-Z]\w*)\s*=\s*'
    r'(?:\([^)]*\)|[A-Za-z_$]\w*)\s*=>',
    re.MULTILINE,
)

_HOC_FUNC_PATTERN = re.compile(
    r'(?:export\s+)?(?:default\s+)?function\s+'
    r'(?P<name>with[A-Z]\w*)\s*\(',
    re.MULTILINE,
)
```

Entity type: `function`
Post-processing: tag as HOC via decorators list `["hoc"]`
Heuristic: name starts with `with` followed by uppercase letter

### Pattern 6: Custom hooks (declaration detection)

Custom hooks are regular function/arrow declarations whose name starts with `use[A-Z]`. They are already captured by the base TS patterns (`_FUNC_PATTERN`, `_ARROW_PATTERN`), so **no new regex** is needed — detection happens in post-processing.

---

## Builtin Sets

### `REACT_HOOKS` — Standard React hooks (filtered from call edges)

```python
REACT_HOOKS: frozenset = frozenset({
    # State hooks
    "useState", "useReducer", "useSyncExternalStore",
    # Effect hooks
    "useEffect", "useLayoutEffect", "useInsertionEffect",
    # Ref hooks
    "useRef", "useImperativeHandle",
    # Context hooks
    "useContext",
    # Memoization hooks
    "useMemo", "useCallback",
    # Transition hooks
    "useTransition", "useDeferredValue",
    # ID hooks
    "useId",
    # Debug hooks
    "useDebugValue",
    # Action hooks (React 19+)
    "useActionState", "useFormStatus", "useOptimistic",
    # Legacy / compatibility
    "use",
})
```

**24 entries.** These are filtered from `calls` to prevent false edges — every React component calls `useState` etc., so edges to them are noise.

### `REACT_BUILTINS` — React global names (filtered from call edges)

```python
REACT_BUILTINS: frozenset = frozenset({
    # Core React API
    "React", "createElement", "createFactory", "cloneElement",
    "isValidElement", "Children",
    # Component base classes
    "Component", "PureComponent",
    # Lifecycle API
    "createRef", "forwardRef", "lazy", "memo", "Suspense",
    "startTransition", "act",
    # Context API
    "createContext",
    # Fragment and portals
    "Fragment", "createPortal",
    # Server components (React 19+)
    "cache", "use",
    # Profiling
    "Profiler", "StrictMode",
    # Concurrent
    "flushSync",
})
```

**24 entries.** Merged with `TS_BUILTINS` at runtime.

### `REACT_COMMON_METHODS` — React method names (filtered from bare calls)

```python
REACT_COMMON_METHODS: frozenset = frozenset({
    # Component lifecycle
    "render", "componentDidMount", "componentDidUpdate",
    "componentWillUnmount", "shouldComponentUpdate",
    "getSnapshotBeforeUpdate", "componentDidCatch",
    "getDerivedStateFromProps", "getDerivedStateFromError",
    # State management
    "setState", "forceUpdate",
    # Ref methods
    "current",
    # Event handlers (common names)
    "onClick", "onChange", "onSubmit", "onBlur", "onFocus",
    "onKeyDown", "onKeyUp", "onMouseEnter", "onMouseLeave",
    # Dispatch / reducer patterns
    "dispatch",
    # Test utilities
    "rerender", "unmount",
})
```

**22 entries.** Merged with `TS_COMMON_METHODS` at runtime.

### `REACT_TYPE_BUILTINS` — React type names (filtered from type_refs)

```python
REACT_TYPE_BUILTINS: frozenset = frozenset({
    # Component types
    "FC", "FunctionComponent", "ComponentType", "ComponentClass",
    "ComponentProps", "ComponentPropsWithRef", "ComponentPropsWithoutRef",
    "ExoticComponent", "LazyExoticComponent", "MemoExoticComponent",
    "NamedExoticComponent", "ForwardRefExoticComponent",
    # Element types
    "ReactNode", "ReactElement", "ReactPortal",
    "JSXElementConstructor",
    # Ref types
    "Ref", "RefObject", "MutableRefObject", "ForwardedRef",
    "RefCallback", "LegacyRef",
    # Event types
    "SyntheticEvent", "MouseEvent", "KeyboardEvent",
    "ChangeEvent", "FormEvent", "FocusEvent",
    "TouchEvent", "WheelEvent", "DragEvent",
    "ClipboardEvent", "AnimationEvent", "TransitionEvent",
    "PointerEvent", "UIEvent", "CompositionEvent",
    # Context types
    "Context", "Provider", "Consumer",
    # State / reducer types
    "Dispatch", "SetStateAction", "Reducer", "ReducerAction",
    "ReducerState",
    # HTML intrinsic types
    "HTMLAttributes", "InputHTMLAttributes", "ButtonHTMLAttributes",
    "FormHTMLAttributes", "SelectHTMLAttributes",
    "TextareaHTMLAttributes", "AnchorHTMLAttributes",
    "ImgHTMLAttributes", "TableHTMLAttributes",
    "SVGAttributes", "CSSProperties",
    "DetailedHTMLProps", "AriaAttributes",
    # Hook return types
    "RefObject", "MutableRefObject",
    # Misc
    "Key", "PropsWithChildren", "PropsWithRef",
    "ReactFragment", "ReactChild", "ReactText",
})
```

**~60 entries.** Merged with `TS_TYPE_BUILTINS` at runtime.

---

## Post-Processing Pipeline

The React extractor overrides `extract()` to call the base pipeline, then applies 3 post-processing steps:

```python
def extract(self, source: str, file_path: str = "") -> List[ASTEntity]:
    entities = super().extract(source, file_path)
    entities = self._detect_custom_hooks(entities)
    entities = self._classify_components(entities, source)
    entities = self._link_props(entities, source)
    return entities
```

### Step 1: Custom Hook Detection

```python
def _detect_custom_hooks(self, entities: List[ASTEntity]) -> List[ASTEntity]:
    """Tag functions named use[A-Z]* as custom hooks."""
    for entity in entities:
        if entity.entity_type == "function":
            bare_name = entity.name.split(".")[-1]
            if re.match(r'^use[A-Z]', bare_name):
                if "hook" not in entity.decorators:
                    entity.decorators.append("hook")
    return entities
```

Why decorators? The `decorators` field is already a `List[str]` on `ASTEntity` and is used for metadata tags. Adding `"hook"` allows downstream graph queries to filter/find all custom hooks without a new field.

### Step 2: Component Classification

```python
_RETURNS_JSX_PATTERN = re.compile(r'return\s*\(?.*<[A-Z]', re.DOTALL)

def _classify_components(
    self, entities: List[ASTEntity], source: str
) -> List[ASTEntity]:
    """Tag function components, class components, and HOCs."""
    lines = source.split("\n")
    for entity in entities:
        bare_name = entity.name.split(".")[-1]

        # Class components: extends Component or PureComponent
        if entity.entity_type == "class":
            if any(b in ("Component", "PureComponent") for b in entity.inherits):
                if "component" not in entity.decorators:
                    entity.decorators.append("component")
            continue

        if entity.entity_type != "function":
            continue

        # HOC: name starts with 'with' + uppercase
        if re.match(r'^with[A-Z]', bare_name):
            if "hoc" not in entity.decorators:
                entity.decorators.append("hoc")
            continue

        # Function component: PascalCase name + returns JSX
        if bare_name[0].isupper():
            body = "\n".join(lines[entity.line_start - 1 : entity.line_end])
            if self._RETURNS_JSX_PATTERN.search(body):
                if "component" not in entity.decorators:
                    entity.decorators.append("component")

    return entities
```

### Step 3: Props Linking

```python
_PROPS_TYPE_PATTERN = re.compile(
    r'(?:props|{[^}]*})\s*:\s*([A-Z][A-Za-z0-9_]*)'
)
_FC_GENERIC_PATTERN = re.compile(
    r'(?:FC|FunctionComponent)\s*<\s*([A-Z][A-Za-z0-9_]*)\s*>'
)

def _link_props(
    self, entities: List[ASTEntity], source: str
) -> List[ASTEntity]:
    """Link components to their Props type via type_refs."""
    lines = source.split("\n")
    for entity in entities:
        if "component" not in entity.decorators:
            continue

        sig_line = lines[entity.line_start - 1] if entity.line_start <= len(lines) else ""

        # Check FC<PropsType> pattern
        m = self._FC_GENERIC_PATTERN.search(sig_line)
        if m:
            props_type = m.group(1)
            if props_type not in entity.type_refs:
                entity.type_refs.append(props_type)
            continue

        # Check (props: PropsType) or ({ x, y }: PropsType) pattern
        m = self._PROPS_TYPE_PATTERN.search(sig_line)
        if m:
            props_type = m.group(1)
            if props_type not in entity.type_refs:
                entity.type_refs.append(props_type)

    return entities
```

---

## Full Code Sketch: `react.py`

```python
"""React language extractor — extends TypeScript with React-specific semantics."""

import re
from typing import Dict, FrozenSet, List

from streamrag.languages.builtins import (
    REACT_BUILTINS,
    REACT_COMMON_METHODS,
    REACT_HOOKS,
    REACT_TYPE_BUILTINS,
    TS_BUILTINS,
    TS_COMMON_METHODS,
    TS_TYPE_BUILTINS,
)
from streamrag.languages.typescript import TypeScriptExtractor
from streamrag.models import ASTEntity


class ReactExtractor(TypeScriptExtractor):
    """Extract code entities from React TSX/JSX source with React semantics."""

    @property
    def language_id(self) -> str:
        return "react"

    @property
    def supported_extensions(self) -> List[str]:
        return [".tsx", ".jsx"]

    def can_handle(self, file_path: str) -> bool:
        return any(file_path.endswith(ext) for ext in self.supported_extensions)

    # ── React-specific declaration patterns ──────────────────────────────

    _REACT_MEMO_PATTERN = re.compile(
        r'(?:export\s+)?(?:default\s+)?(?:const|let|var)\s+'
        r'(?P<name>[A-Za-z_$]\w*)\s*=\s*'
        r'(?:React\.)?memo\s*\(',
        re.MULTILINE,
    )

    _REACT_FORWARD_REF_PATTERN = re.compile(
        r'(?:export\s+)?(?:default\s+)?(?:const|let|var)\s+'
        r'(?P<name>[A-Za-z_$]\w*)\s*=\s*'
        r'(?:React\.)?forwardRef\s*(?:<[^>]*>)?\s*\(',
        re.MULTILINE,
    )

    _REACT_LAZY_PATTERN = re.compile(
        r'(?:export\s+)?(?:const|let|var)\s+'
        r'(?P<name>[A-Za-z_$]\w*)\s*=\s*'
        r'(?:React\.)?lazy\s*\(',
        re.MULTILINE,
    )

    _CREATE_CONTEXT_PATTERN = re.compile(
        r'(?:export\s+)?(?:const|let|var)\s+'
        r'(?P<name>[A-Za-z_$]\w*)\s*=\s*'
        r'(?:React\.)?createContext\s*(?:<[^>]*>)?\s*\(',
        re.MULTILINE,
    )

    _HOC_ARROW_PATTERN = re.compile(
        r'(?:export\s+)?(?:const|let|var)\s+'
        r'(?P<name>with[A-Z]\w*)\s*=\s*'
        r'(?:\([^)]*\)|[A-Za-z_$]\w*)\s*=>',
        re.MULTILINE,
    )

    _HOC_FUNC_PATTERN = re.compile(
        r'(?:export\s+)?(?:default\s+)?function\s+'
        r'(?P<name>with[A-Z]\w*)\s*\(',
        re.MULTILINE,
    )

    def _get_declaration_patterns(self) -> Dict[str, List[re.Pattern]]:
        """TypeScript patterns + React wrapper patterns."""
        base = super()._get_declaration_patterns()
        # Add React patterns to function category
        base["function"].extend([
            self._REACT_MEMO_PATTERN,
            self._REACT_FORWARD_REF_PATTERN,
            self._HOC_ARROW_PATTERN,
            self._HOC_FUNC_PATTERN,
        ])
        # Add React patterns to variable category
        base["variable"].extend([
            self._REACT_LAZY_PATTERN,
            self._CREATE_CONTEXT_PATTERN,
        ])
        return base

    # ── Builtin overrides ────────────────────────────────────────────────

    _COMBINED_BUILTINS: FrozenSet[str] = TS_BUILTINS | REACT_BUILTINS | REACT_HOOKS
    _COMBINED_COMMON: FrozenSet[str] = TS_COMMON_METHODS | REACT_COMMON_METHODS
    _COMBINED_TYPE_BUILTINS: FrozenSet[str] = TS_TYPE_BUILTINS | REACT_TYPE_BUILTINS

    def _get_builtin_names(self) -> FrozenSet[str]:
        return self._COMBINED_BUILTINS

    def _get_common_methods(self) -> FrozenSet[str]:
        return self._COMBINED_COMMON

    def _extract_type_refs_from_text(self, text: str) -> List[str]:
        """Type refs filtered with React type builtins included."""
        refs = []
        seen = set()
        for pattern in (self._TYPE_REF_PATTERN, self._GENERIC_REF_PATTERN):
            for m in pattern.finditer(text):
                name = m.group(1)
                if name not in seen and name not in self._COMBINED_TYPE_BUILTINS:
                    seen.add(name)
                    refs.append(name)
        return refs

    # ── Post-processing pipeline ─────────────────────────────────────────

    def extract(self, source: str, file_path: str = "") -> List[ASTEntity]:
        entities = super().extract(source, file_path)
        entities = self._detect_custom_hooks(entities)
        entities = self._classify_components(entities, source)
        entities = self._link_props(entities, source)
        return entities

    _CUSTOM_HOOK_PATTERN = re.compile(r'^use[A-Z]')

    def _detect_custom_hooks(self, entities: List[ASTEntity]) -> List[ASTEntity]:
        for entity in entities:
            if entity.entity_type == "function":
                bare = entity.name.split(".")[-1]
                if self._CUSTOM_HOOK_PATTERN.match(bare):
                    if "hook" not in entity.decorators:
                        entity.decorators.append("hook")
        return entities

    _RETURNS_JSX = re.compile(r'return\s*\(?.*<[A-Z]', re.DOTALL)

    def _classify_components(
        self, entities: List[ASTEntity], source: str
    ) -> List[ASTEntity]:
        lines = source.split("\n")
        for entity in entities:
            bare = entity.name.split(".")[-1]
            if entity.entity_type == "class":
                if any(b in ("Component", "PureComponent") for b in entity.inherits):
                    if "component" not in entity.decorators:
                        entity.decorators.append("component")
                continue
            if entity.entity_type != "function":
                continue
            if re.match(r'^with[A-Z]', bare):
                if "hoc" not in entity.decorators:
                    entity.decorators.append("hoc")
                continue
            if bare[0:1].isupper():
                body = "\n".join(lines[entity.line_start - 1 : entity.line_end])
                if self._RETURNS_JSX.search(body):
                    if "component" not in entity.decorators:
                        entity.decorators.append("component")
        return entities

    _PROPS_TYPE = re.compile(r'(?:props|{[^}]*})\s*:\s*([A-Z][A-Za-z0-9_]*)')
    _FC_GENERIC = re.compile(r'(?:FC|FunctionComponent)\s*<\s*([A-Z][A-Za-z0-9_]*)\s*>')

    def _link_props(
        self, entities: List[ASTEntity], source: str
    ) -> List[ASTEntity]:
        lines = source.split("\n")
        for entity in entities:
            if "component" not in entity.decorators:
                continue
            sig_line = lines[entity.line_start - 1] if entity.line_start <= len(lines) else ""
            m = self._FC_GENERIC.search(sig_line)
            if m:
                props_type = m.group(1)
                if props_type not in entity.type_refs:
                    entity.type_refs.append(props_type)
                continue
            m = self._PROPS_TYPE.search(sig_line)
            if m:
                props_type = m.group(1)
                if props_type not in entity.type_refs:
                    entity.type_refs.append(props_type)
        return entities
```

Estimated: ~160 lines (comparable to `typescript.py` at 183 lines).

---

## Registry Integration

### Extension Ownership

| Extension | Current owner | New owner | Reason |
|-----------|--------------|-----------|--------|
| `.tsx` | TypeScriptExtractor | **ReactExtractor** | TSX is React by definition |
| `.jsx` | JavaScriptExtractor | **ReactExtractor** | JSX is React by definition |
| `.ts` | TypeScriptExtractor | TypeScriptExtractor | No change |
| `.js` | JavaScriptExtractor | JavaScriptExtractor | No change |
| `.mjs` | JavaScriptExtractor | JavaScriptExtractor | No change |
| `.cjs` | JavaScriptExtractor | JavaScriptExtractor | No change |

### TypeScript Extension Change

`TypeScriptExtractor.supported_extensions` narrows from `[".ts", ".tsx"]` to `[".ts"]`.

### JavaScript Extension Change

`JavaScriptExtractor.supported_extensions` narrows from `[".js", ".jsx", ".mjs", ".cjs"]` to `[".js", ".mjs", ".cjs"]`.

### Registry Registration Order

```python
def create_default_registry() -> ExtractorRegistry:
    from streamrag.languages.python import PythonExtractor
    from streamrag.languages.react import ReactExtractor         # NEW
    from streamrag.languages.typescript import TypeScriptExtractor
    from streamrag.languages.javascript import JavaScriptExtractor
    from streamrag.languages.rust import RustExtractor
    from streamrag.languages.cpp import CppExtractor
    from streamrag.languages.c import CExtractor
    from streamrag.languages.java import JavaExtractor

    registry = ExtractorRegistry()
    registry.register(PythonExtractor())
    registry.register(ReactExtractor())          # Before TS/JS
    registry.register(TypeScriptExtractor())
    registry.register(JavaScriptExtractor())
    registry.register(RustExtractor())
    registry.register(CppExtractor())
    registry.register(CExtractor())
    registry.register(JavaExtractor())
    return registry
```

The extension cache in `ExtractorRegistry.register()` maps `.tsx` → ReactExtractor and `.jsx` → ReactExtractor because React registers first. TypeScript still claims `.ts`, JavaScript claims `.js`/`.mjs`/`.cjs`.

---

## Rust Implementation: `react.rs`

Port of `react.py` for `streamrag-extract` crate.

### File Location

```
rust/crates/streamrag-extract/src/react.rs
```

### Structure

```rust
use once_cell::sync::Lazy;
use regex::Regex;
use std::collections::HashSet;

use crate::builtins::{
    REACT_BUILTINS, REACT_COMMON_METHODS, REACT_HOOKS,
    REACT_TYPE_BUILTINS, TS_BUILTINS, TS_COMMON_METHODS, TS_TYPE_BUILTINS,
};
use crate::regex_base::{extract_entities, RegexExtractorImpl};
use crate::traits::LanguageExtractor;
use crate::typescript::TypeScriptExtractorImpl;
use streamrag_core::models::{ASTEntity, EntityType};

pub struct ReactExtractor;

impl LanguageExtractor for ReactExtractor {
    fn can_handle(&self, file_path: &str) -> bool {
        file_path.ends_with(".tsx") || file_path.ends_with(".jsx")
    }

    fn extract(&self, source: &str, file_path: &str) -> Vec<ASTEntity> {
        let mut entities = extract_entities(source, &ReactExtractorImpl);
        detect_custom_hooks(&mut entities);
        classify_components(&mut entities, source);
        link_props(&mut entities, source);
        entities
    }

    fn language_id(&self) -> &'static str {
        "react"
    }

    fn supported_extensions(&self) -> &[&'static str] {
        &[".tsx", ".jsx"]
    }
}
```

### React-Specific Patterns (Rust)

```rust
static REACT_MEMO_PATTERN: Lazy<Regex> = Lazy::new(|| {
    Regex::new(
        r"(?:export\s+)?(?:default\s+)?(?:const|let|var)\s+(?P<name>[A-Za-z_$]\w*)\s*=\s*(?:React\.)?memo\s*\("
    ).unwrap()
});

static REACT_FORWARD_REF_PATTERN: Lazy<Regex> = Lazy::new(|| {
    Regex::new(
        r"(?:export\s+)?(?:default\s+)?(?:const|let|var)\s+(?P<name>[A-Za-z_$]\w*)\s*=\s*(?:React\.)?forwardRef\s*(?:<[^>]*>)?\s*\("
    ).unwrap()
});

static REACT_LAZY_PATTERN: Lazy<Regex> = Lazy::new(|| {
    Regex::new(
        r"(?:export\s+)?(?:const|let|var)\s+(?P<name>[A-Za-z_$]\w*)\s*=\s*(?:React\.)?lazy\s*\("
    ).unwrap()
});

static CREATE_CONTEXT_PATTERN: Lazy<Regex> = Lazy::new(|| {
    Regex::new(
        r"(?:export\s+)?(?:const|let|var)\s+(?P<name>[A-Za-z_$]\w*)\s*=\s*(?:React\.)?createContext\s*(?:<[^>]*>)?\s*\("
    ).unwrap()
});

static HOC_ARROW_PATTERN: Lazy<Regex> = Lazy::new(|| {
    Regex::new(
        r"(?:export\s+)?(?:const|let|var)\s+(?P<name>with[A-Z]\w*)\s*=\s*(?:\([^)]*\)|[A-Za-z_$]\w*)\s*=>"
    ).unwrap()
});

static HOC_FUNC_PATTERN: Lazy<Regex> = Lazy::new(|| {
    Regex::new(
        r"(?:export\s+)?(?:default\s+)?function\s+(?P<name>with[A-Z]\w*)\s*\("
    ).unwrap()
});
```

### Post-Processing (Rust)

```rust
static CUSTOM_HOOK_RE: Lazy<Regex> = Lazy::new(|| Regex::new(r"^use[A-Z]").unwrap());
static RETURNS_JSX_RE: Lazy<Regex> = Lazy::new(|| Regex::new(r"(?s)return\s*\(?.*<[A-Z]").unwrap());
static HOC_NAME_RE: Lazy<Regex> = Lazy::new(|| Regex::new(r"^with[A-Z]").unwrap());
static PROPS_TYPE_RE: Lazy<Regex> = Lazy::new(|| {
    Regex::new(r"(?:props|\{[^}]*\})\s*:\s*([A-Z][A-Za-z0-9_]*)").unwrap()
});
static FC_GENERIC_RE: Lazy<Regex> = Lazy::new(|| {
    Regex::new(r"(?:FC|FunctionComponent)\s*<\s*([A-Z][A-Za-z0-9_]*)\s*>").unwrap()
});

fn detect_custom_hooks(entities: &mut [ASTEntity]) {
    for entity in entities.iter_mut() {
        if entity.entity_type == EntityType::Function {
            let bare = entity.name.rsplit('.').next().unwrap_or(&entity.name);
            if CUSTOM_HOOK_RE.is_match(bare) && !entity.decorators.contains(&"hook".to_string()) {
                entity.decorators.push("hook".to_string());
            }
        }
    }
}

fn classify_components(entities: &mut [ASTEntity], source: &str) {
    let lines: Vec<&str> = source.lines().collect();
    for entity in entities.iter_mut() {
        let bare = entity.name.rsplit('.').next().unwrap_or(&entity.name);
        match entity.entity_type {
            EntityType::Class => {
                if entity.inherits.iter().any(|b| b == "Component" || b == "PureComponent") {
                    if !entity.decorators.contains(&"component".to_string()) {
                        entity.decorators.push("component".to_string());
                    }
                }
            }
            EntityType::Function => {
                if HOC_NAME_RE.is_match(bare) {
                    if !entity.decorators.contains(&"hoc".to_string()) {
                        entity.decorators.push("hoc".to_string());
                    }
                } else if bare.starts_with(|c: char| c.is_uppercase()) {
                    let start = (entity.line_start as usize).saturating_sub(1);
                    let end = (entity.line_end as usize).min(lines.len());
                    let body = lines[start..end].join("\n");
                    if RETURNS_JSX_RE.is_match(&body) {
                        if !entity.decorators.contains(&"component".to_string()) {
                            entity.decorators.push("component".to_string());
                        }
                    }
                }
            }
            _ => {}
        }
    }
}

fn link_props(entities: &mut [ASTEntity], source: &str) {
    let lines: Vec<&str> = source.lines().collect();
    for entity in entities.iter_mut() {
        if !entity.decorators.contains(&"component".to_string()) {
            continue;
        }
        let idx = (entity.line_start as usize).saturating_sub(1);
        let sig_line = lines.get(idx).copied().unwrap_or("");

        if let Some(caps) = FC_GENERIC_RE.captures(sig_line) {
            let props_type = caps.get(1).unwrap().as_str().to_string();
            if !entity.type_refs.contains(&props_type) {
                entity.type_refs.push(props_type);
            }
        } else if let Some(caps) = PROPS_TYPE_RE.captures(sig_line) {
            let props_type = caps.get(1).unwrap().as_str().to_string();
            if !entity.type_refs.contains(&props_type) {
                entity.type_refs.push(props_type);
            }
        }
    }
}
```

### Rust Builtins Addition

In `rust/crates/streamrag-extract/src/builtins.rs`:

```rust
pub static REACT_HOOKS: Lazy<HashSet<&'static str>> = Lazy::new(|| {
    vec![
        "useState", "useReducer", "useSyncExternalStore",
        "useEffect", "useLayoutEffect", "useInsertionEffect",
        "useRef", "useImperativeHandle", "useContext",
        "useMemo", "useCallback",
        "useTransition", "useDeferredValue",
        "useId", "useDebugValue",
        "useActionState", "useFormStatus", "useOptimistic",
        "use",
    ].into_iter().collect()
});

pub static REACT_BUILTINS: Lazy<HashSet<&'static str>> = Lazy::new(|| {
    vec![
        "React", "createElement", "createFactory", "cloneElement",
        "isValidElement", "Children",
        "Component", "PureComponent",
        "createRef", "forwardRef", "lazy", "memo", "Suspense",
        "startTransition", "act",
        "createContext",
        "Fragment", "createPortal",
        "cache", "use",
        "Profiler", "StrictMode",
        "flushSync",
    ].into_iter().collect()
});

pub static REACT_COMMON_METHODS: Lazy<HashSet<&'static str>> = Lazy::new(|| {
    vec![
        "render", "componentDidMount", "componentDidUpdate",
        "componentWillUnmount", "shouldComponentUpdate",
        "getSnapshotBeforeUpdate", "componentDidCatch",
        "getDerivedStateFromProps", "getDerivedStateFromError",
        "setState", "forceUpdate", "current",
        "onClick", "onChange", "onSubmit", "onBlur", "onFocus",
        "onKeyDown", "onKeyUp", "onMouseEnter", "onMouseLeave",
        "dispatch", "rerender", "unmount",
    ].into_iter().collect()
});

pub static REACT_TYPE_BUILTINS: Lazy<HashSet<&'static str>> = Lazy::new(|| {
    vec![
        "FC", "FunctionComponent", "ComponentType", "ComponentClass",
        "ComponentProps", "ComponentPropsWithRef", "ComponentPropsWithoutRef",
        "ExoticComponent", "LazyExoticComponent", "MemoExoticComponent",
        "NamedExoticComponent", "ForwardRefExoticComponent",
        "ReactNode", "ReactElement", "ReactPortal",
        "JSXElementConstructor",
        "Ref", "RefObject", "MutableRefObject", "ForwardedRef",
        "RefCallback", "LegacyRef",
        "SyntheticEvent", "MouseEvent", "KeyboardEvent",
        "ChangeEvent", "FormEvent", "FocusEvent",
        "TouchEvent", "WheelEvent", "DragEvent",
        "ClipboardEvent", "AnimationEvent", "TransitionEvent",
        "PointerEvent", "UIEvent", "CompositionEvent",
        "Context", "Provider", "Consumer",
        "Dispatch", "SetStateAction", "Reducer", "ReducerAction", "ReducerState",
        "HTMLAttributes", "InputHTMLAttributes", "ButtonHTMLAttributes",
        "FormHTMLAttributes", "SelectHTMLAttributes",
        "TextareaHTMLAttributes", "AnchorHTMLAttributes",
        "ImgHTMLAttributes", "TableHTMLAttributes",
        "SVGAttributes", "CSSProperties",
        "DetailedHTMLProps", "AriaAttributes",
        "Key", "PropsWithChildren", "PropsWithRef",
        "ReactFragment", "ReactChild", "ReactText",
    ].into_iter().collect()
});
```

### Rust Registry Update

In `create_default_registry()`:

```rust
pub fn create_default_registry() -> ExtractorRegistry {
    let mut registry = ExtractorRegistry::new();
    registry.register(Box::new(PythonExtractor));
    registry.register(Box::new(ReactExtractor));      // Before TS/JS
    registry.register(Box::new(TypeScriptExtractor));
    registry.register(Box::new(JavaScriptExtractor));
    registry.register(Box::new(RustExtractor));
    registry.register(Box::new(CppExtractor));
    registry.register(Box::new(CExtractor));
    registry.register(Box::new(JavaExtractor));
    registry
}
```

---

## Testing Strategy

### Test Group 1: React API Wrapper Extraction

```python
def test_react_memo():
    code = (
        "import React from 'react';\n"
        "\n"
        "function BaseCard({ title }: CardProps) {\n"
        "  return <div>{title}</div>;\n"
        "}\n"
        "\n"
        "const Card = React.memo(BaseCard);\n"
    )
    entities = ext.extract(code, "Card.tsx")
    card = [e for e in entities if e.name == "Card"]
    assert len(card) == 1
    assert "BaseCard" in card[0].calls


def test_react_memo_inline():
    code = (
        "export const MemoList = memo(({ items }: ListProps) => {\n"
        "  return <ul>{items.map(i => <li key={i}>{i}</li>)}</ul>;\n"
        "});\n"
    )
    entities = ext.extract(code, "List.tsx")
    memo_list = [e for e in entities if e.name == "MemoList"]
    assert len(memo_list) == 1


def test_react_forward_ref():
    code = (
        "const FancyInput = React.forwardRef<HTMLInputElement, InputProps>(\n"
        "  (props, ref) => {\n"
        "    return <input ref={ref} className='fancy' {...props} />;\n"
        "  }\n"
        ");\n"
    )
    entities = ext.extract(code, "FancyInput.tsx")
    fancy = [e for e in entities if e.name == "FancyInput"]
    assert len(fancy) == 1


def test_react_lazy():
    code = (
        "const LazyDashboard = React.lazy(\n"
        "  () => import('./Dashboard')\n"
        ");\n"
    )
    entities = ext.extract(code, "routes.tsx")
    lazy_d = [e for e in entities if e.name == "LazyDashboard"]
    assert len(lazy_d) == 1
    assert lazy_d[0].entity_type == "variable"


def test_create_context():
    code = (
        "const ThemeContext = createContext<Theme>({\n"
        "  color: 'blue',\n"
        "  font: 'sans-serif'\n"
        "});\n"
    )
    entities = ext.extract(code, "theme.tsx")
    ctx = [e for e in entities if e.name == "ThemeContext"]
    assert len(ctx) == 1
    assert ctx[0].entity_type == "variable"
```

### Test Group 2: Custom Hook Detection

```python
def test_custom_hook_tagged():
    code = (
        "function useAuth() {\n"
        "  const [user, setUser] = useState(null);\n"
        "  useEffect(() => { fetchUser(); }, []);\n"
        "  return { user, login, logout };\n"
        "}\n"
    )
    entities = ext.extract(code, "hooks.tsx")
    hook = [e for e in entities if e.name == "useAuth"]
    assert len(hook) == 1
    assert "hook" in hook[0].decorators


def test_arrow_custom_hook():
    code = (
        "export const useLocalStorage = <T>(key: string, initial: T) => {\n"
        "  const [value, setValue] = useState(initial);\n"
        "  return [value, setValue] as const;\n"
        "};\n"
    )
    entities = ext.extract(code, "useLocalStorage.tsx")
    hook = [e for e in entities if e.name == "useLocalStorage"]
    assert len(hook) == 1
    assert "hook" in hook[0].decorators


def test_regular_function_not_hook():
    code = (
        "function fetchData(url: string) {\n"
        "  return fetch(url).then(r => r.json());\n"
        "}\n"
    )
    entities = ext.extract(code, "utils.tsx")
    func = [e for e in entities if e.name == "fetchData"]
    assert "hook" not in func[0].decorators
```

### Test Group 3: Component Classification

```python
def test_function_component_tagged():
    code = (
        "function Header({ title }: HeaderProps) {\n"
        "  return <h1>{title}</h1>;\n"
        "}\n"
    )
    entities = ext.extract(code, "Header.tsx")
    header = [e for e in entities if e.name == "Header"]
    assert "component" in header[0].decorators


def test_arrow_component_tagged():
    code = (
        "const Footer: FC<FooterProps> = ({ links }) => {\n"
        "  return (\n"
        "    <footer>\n"
        "      {links.map(l => <a key={l.href} href={l.href}>{l.text}</a>)}\n"
        "    </footer>\n"
        "  );\n"
        "};\n"
    )
    entities = ext.extract(code, "Footer.tsx")
    footer = [e for e in entities if e.name == "Footer"]
    assert "component" in footer[0].decorators


def test_class_component_tagged():
    code = (
        "class ErrorBoundary extends Component<Props, State> {\n"
        "  componentDidCatch(error: Error) {\n"
        "    this.setState({ hasError: true });\n"
        "  }\n"
        "\n"
        "  render() {\n"
        "    if (this.state.hasError) return <Fallback />;\n"
        "    return this.props.children;\n"
        "  }\n"
        "}\n"
    )
    entities = ext.extract(code, "ErrorBoundary.tsx")
    eb = [e for e in entities if e.name == "ErrorBoundary"]
    assert "component" in eb[0].decorators
    assert "Component" in eb[0].inherits


def test_hoc_tagged():
    code = (
        "function withAuth(WrappedComponent: ComponentType) {\n"
        "  return function AuthGuard(props: any) {\n"
        "    const { user } = useAuth();\n"
        "    if (!user) return <Redirect to='/login' />;\n"
        "    return <WrappedComponent {...props} />;\n"
        "  };\n"
        "}\n"
    )
    entities = ext.extract(code, "withAuth.tsx")
    hoc = [e for e in entities if e.name == "withAuth"]
    assert "hoc" in hoc[0].decorators


def test_utility_function_not_component():
    code = (
        "function formatDate(date: Date): string {\n"
        "  return date.toISOString().split('T')[0];\n"
        "}\n"
    )
    entities = ext.extract(code, "utils.tsx")
    func = [e for e in entities if e.name == "formatDate"]
    assert "component" not in func[0].decorators
```

### Test Group 4: Props Linking

```python
def test_fc_generic_props():
    code = (
        "const Button: FC<ButtonProps> = ({ label, onClick }) => {\n"
        "  return <button onClick={onClick}>{label}</button>;\n"
        "};\n"
    )
    entities = ext.extract(code, "Button.tsx")
    btn = [e for e in entities if e.name == "Button"]
    assert "ButtonProps" in btn[0].type_refs


def test_inline_props_type():
    code = (
        "function Avatar(props: AvatarProps) {\n"
        "  return <img src={props.src} alt={props.alt} />;\n"
        "}\n"
    )
    entities = ext.extract(code, "Avatar.tsx")
    avatar = [e for e in entities if e.name == "Avatar"]
    assert "AvatarProps" in avatar[0].type_refs


def test_destructured_props_type():
    code = (
        "function Card({ title, body }: CardProps) {\n"
        "  return <div><h2>{title}</h2><p>{body}</p></div>;\n"
        "}\n"
    )
    entities = ext.extract(code, "Card.tsx")
    card = [e for e in entities if e.name == "Card"]
    assert "CardProps" in card[0].type_refs
```

### Test Group 5: Builtin Filtering

```python
def test_react_hooks_not_in_calls():
    code = (
        "function Counter() {\n"
        "  const [count, setCount] = useState(0);\n"
        "  useEffect(() => { document.title = `${count}`; }, [count]);\n"
        "  const memoized = useMemo(() => expensive(count), [count]);\n"
        "  return <div>{count}</div>;\n"
        "}\n"
    )
    entities = ext.extract(code, "Counter.tsx")
    counter = [e for e in entities if e.name == "Counter"]
    calls = counter[0].calls
    # Standard hooks should be filtered
    assert "useState" not in calls
    assert "useEffect" not in calls
    assert "useMemo" not in calls
    # User function should remain
    assert "expensive" in calls


def test_custom_hook_call_kept():
    code = (
        "function ProfilePage() {\n"
        "  const { user } = useAuth();\n"
        "  const theme = useTheme();\n"
        "  return <Profile user={user} theme={theme} />;\n"
        "}\n"
    )
    entities = ext.extract(code, "ProfilePage.tsx")
    page = [e for e in entities if e.name == "ProfilePage"]
    calls = page[0].calls
    # Custom hooks should NOT be filtered — they're user-defined
    assert "useAuth" in calls
    assert "useTheme" in calls
```

### Test Group 6: Registry Integration

```python
def test_tsx_uses_react_extractor():
    from streamrag.languages.registry import create_default_registry
    registry = create_default_registry()
    ext = registry.get_extractor("component.tsx")
    assert ext is not None
    assert ext.language_id == "react"


def test_jsx_uses_react_extractor():
    from streamrag.languages.registry import create_default_registry
    registry = create_default_registry()
    ext = registry.get_extractor("component.jsx")
    assert ext is not None
    assert ext.language_id == "react"


def test_ts_still_uses_typescript_extractor():
    from streamrag.languages.registry import create_default_registry
    registry = create_default_registry()
    ext = registry.get_extractor("module.ts")
    assert ext is not None
    assert ext.language_id == "typescript"


def test_js_still_uses_javascript_extractor():
    from streamrag.languages.registry import create_default_registry
    registry = create_default_registry()
    ext = registry.get_extractor("module.js")
    assert ext is not None
    assert ext.language_id == "javascript"
```

### Test Group 7: Backward Compatibility

```python
def test_react_extractor_handles_plain_typescript():
    """React extractor should still handle TS code without React patterns."""
    code = (
        "interface User {\n"
        "  name: string;\n"
        "  age: number;\n"
        "}\n"
        "\n"
        "function greet(user: User): string {\n"
        "  return `Hello, ${user.name}`;\n"
        "}\n"
    )
    entities = ext.extract(code, "utils.tsx")
    assert len([e for e in entities if e.name == "User"]) == 1
    assert len([e for e in entities if e.name == "greet"]) == 1


def test_react_extractor_handles_imports():
    """Import extraction should work identically to TypeScript."""
    code = (
        "import React, { useState, useEffect } from 'react';\n"
        "import { Button } from './components';\n"
    )
    entities = ext.extract(code, "app.tsx")
    imports = [e for e in entities if e.entity_type == "import"]
    names = {e.name for e in imports}
    assert "React" in names
    assert "useState" in names
    assert "useEffect" in names
    assert "Button" in names
```

### Test Group 8: Complex Real-World Patterns

```python
def test_full_react_component_file():
    code = (
        "import React, { useState, useCallback } from 'react';\n"
        "import { useAuth } from '../hooks/useAuth';\n"
        "import { Button } from '../components/Button';\n"
        "\n"
        "interface TodoListProps {\n"
        "  initialItems: string[];\n"
        "}\n"
        "\n"
        "const TodoList: FC<TodoListProps> = ({ initialItems }) => {\n"
        "  const [items, setItems] = useState(initialItems);\n"
        "  const { user } = useAuth();\n"
        "\n"
        "  const handleAdd = useCallback((text: string) => {\n"
        "    setItems(prev => [...prev, text]);\n"
        "  }, []);\n"
        "\n"
        "  return (\n"
        "    <div>\n"
        "      <h1>{user.name}'s Todos</h1>\n"
        "      {items.map(item => <TodoItem key={item} text={item} />)}\n"
        "      <Button onClick={handleAdd}>Add</Button>\n"
        "    </div>\n"
        "  );\n"
        "};\n"
        "\n"
        "export default React.memo(TodoList);\n"
    )
    entities = ext.extract(code, "TodoList.tsx")

    # Component detected and tagged
    todo_list = [e for e in entities if e.name == "TodoList"][0]
    assert "component" in todo_list.decorators
    assert "TodoListProps" in todo_list.type_refs

    # Custom hook call preserved, standard hooks filtered
    assert "useAuth" in todo_list.calls
    assert "useState" not in todo_list.calls
    assert "useCallback" not in todo_list.calls

    # JSX components in calls
    assert "TodoItem" in todo_list.calls
    assert "Button" in todo_list.calls

    # Imports extracted
    import_names = {e.name for e in entities if e.entity_type == "import"}
    assert {"React", "useState", "useCallback", "useAuth", "Button"} <= import_names

    # Interface extracted
    assert len([e for e in entities if e.name == "TodoListProps"]) == 1
```

---

## Implementation Order

1. **`builtins.py`** — Add 4 new frozen sets (`REACT_HOOKS`, `REACT_BUILTINS`, `REACT_COMMON_METHODS`, `REACT_TYPE_BUILTINS`)
2. **`react.py`** — New ReactExtractor class with patterns + post-processing
3. **`typescript.py`** — Narrow `supported_extensions` from `[".ts", ".tsx"]` to `[".ts"]`
4. **`javascript.py`** — Narrow `supported_extensions` from `[".js", ".jsx", ".mjs", ".cjs"]` to `[".js", ".mjs", ".cjs"]`
5. **`registry.py`** — Register ReactExtractor before TS/JS
6. **`tests/test_react_extractor.py`** — All test groups (1–8)
7. **Rust: `builtins.rs`** — Add React builtin sets
8. **Rust: `react.rs`** — Port ReactExtractor
9. **Rust: `registry.rs`** — Register React before TS/JS
10. **Rust: `typescript.rs` / `javascript.rs`** — Narrow extensions
11. **Rust: tests** — Port all Python test groups
