"""Parity tests for ReactASTExtractor — mirrors test_react_extractor.py."""

import pytest

try:
    from streamrag.languages.react_ast import ReactASTExtractor, _is_available
    ts_available = _is_available()
except ImportError:
    ts_available = False

pytestmark = pytest.mark.skipif(not ts_available, reason="tree-sitter not installed")


@pytest.fixture
def ext():
    return ReactASTExtractor()


# ── Test Group 1: React API Wrapper Extraction ─────────────────────────


def test_react_memo(ext):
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
    assert card[0].entity_type == "function"


def test_react_memo_inline(ext):
    code = (
        "export const MemoList = memo(({ items }: ListProps) => {\n"
        "  return <ul>{items.map(i => <li key={i}>{i}</li>)}</ul>;\n"
        "});\n"
    )
    entities = ext.extract(code, "List.tsx")
    memo_list = [e for e in entities if e.name == "MemoList"]
    assert len(memo_list) == 1


def test_react_forward_ref(ext):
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


def test_react_lazy(ext):
    code = (
        "const LazyDashboard = React.lazy(\n"
        "  () => import('./Dashboard')\n"
        ");\n"
    )
    entities = ext.extract(code, "routes.tsx")
    lazy_d = [e for e in entities if e.name == "LazyDashboard"]
    assert len(lazy_d) == 1
    assert lazy_d[0].entity_type == "variable"


def test_create_context(ext):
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


# ── Test Group 2: Custom Hook Detection ────────────────────────────────


def test_custom_hook_tagged(ext):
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


def test_arrow_custom_hook(ext):
    code = (
        "export const useLocalStorage = (key: string, initial: any) => {\n"
        "  const [value, setValue] = useState(initial);\n"
        "  return [value, setValue] as const;\n"
        "};\n"
    )
    entities = ext.extract(code, "useLocalStorage.tsx")
    hook = [e for e in entities if e.name == "useLocalStorage"]
    assert len(hook) == 1
    assert "hook" in hook[0].decorators


def test_regular_function_not_hook(ext):
    code = (
        "function fetchData(url: string) {\n"
        "  return fetch(url).then(r => r.json());\n"
        "}\n"
    )
    entities = ext.extract(code, "utils.tsx")
    func = [e for e in entities if e.name == "fetchData"]
    assert "hook" not in func[0].decorators


# ── Test Group 3: Component Classification ─────────────────────────────


def test_function_component_tagged(ext):
    code = (
        "function Header(props: HeaderProps) {\n"
        "  return <Title>hello</Title>;\n"
        "}\n"
    )
    entities = ext.extract(code, "Header.tsx")
    header = [e for e in entities if e.name == "Header"]
    assert "component" in header[0].decorators


def test_arrow_component_tagged(ext):
    code = (
        "const Footer: FC<FooterProps> = (props) => {\n"
        "  return (\n"
        "    <Container>\n"
        "      content\n"
        "    </Container>\n"
        "  );\n"
        "};\n"
    )
    entities = ext.extract(code, "Footer.tsx")
    footer = [e for e in entities if e.name == "Footer"]
    assert "component" in footer[0].decorators


def test_class_component_tagged(ext):
    code = (
        "class ErrorBoundary extends Component {\n"
        "  componentDidCatch(error) {\n"
        "    this.setState(true);\n"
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


def test_hoc_tagged(ext):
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


def test_utility_function_not_component(ext):
    code = (
        "function formatDate(date: Date): string {\n"
        "  return date.toISOString().split('T')[0];\n"
        "}\n"
    )
    entities = ext.extract(code, "utils.tsx")
    func = [e for e in entities if e.name == "formatDate"]
    assert "component" not in func[0].decorators


# ── Test Group 4: Props Linking ────────────────────────────────────────


def test_fc_generic_props(ext):
    code = (
        "const Button: FC<ButtonProps> = ({ label, onClick }) => {\n"
        "  return <button onClick={onClick}>{label}</button>;\n"
        "};\n"
    )
    entities = ext.extract(code, "Button.tsx")
    btn = [e for e in entities if e.name == "Button"]
    assert "ButtonProps" in btn[0].type_refs


def test_inline_props_type(ext):
    code = (
        "function Avatar(props: AvatarProps) {\n"
        "  return <img src={props.src} alt={props.alt} />;\n"
        "}\n"
    )
    entities = ext.extract(code, "Avatar.tsx")
    avatar = [e for e in entities if e.name == "Avatar"]
    assert "AvatarProps" in avatar[0].type_refs


def test_destructured_props_type(ext):
    code = (
        "function Card({ title, body }: CardProps) {\n"
        "  return <div><h2>{title}</h2><p>{body}</p></div>;\n"
        "}\n"
    )
    entities = ext.extract(code, "Card.tsx")
    card = [e for e in entities if e.name == "Card"]
    assert "CardProps" in card[0].type_refs


# ── Test Group 5: Builtin Filtering ────────────────────────────────────


def test_react_hooks_not_in_calls(ext):
    code = (
        "function Counter() {\n"
        "  const count = useState(0);\n"
        "  useEffect(update);\n"
        "  const memoized = useMemo(expensive);\n"
        "  const result = expensive();\n"
        "  return <Display />;\n"
        "}\n"
    )
    entities = ext.extract(code, "Counter.tsx")
    counter = [e for e in entities if e.name == "Counter"]
    calls = counter[0].calls
    assert "useState" not in calls
    assert "useEffect" not in calls
    assert "useMemo" not in calls
    assert "expensive" in calls


def test_custom_hook_call_kept(ext):
    code = (
        "function ProfilePage() {\n"
        "  const user = useAuth();\n"
        "  const theme = useTheme();\n"
        "  return <Profile />;\n"
        "}\n"
    )
    entities = ext.extract(code, "ProfilePage.tsx")
    page = [e for e in entities if e.name == "ProfilePage"]
    calls = page[0].calls
    assert "useAuth" in calls
    assert "useTheme" in calls


# ── Test Group 6: Registry Integration ─────────────────────────────────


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


# ── Test Group 7: Backward Compatibility ───────────────────────────────


def test_react_extractor_handles_plain_typescript(ext):
    """React extractor should still handle TS code without React patterns."""
    code = (
        "interface User {\n"
        "  name: string;\n"
        "  age: number;\n"
        "}\n"
        "\n"
        "function greet(user: User): string {\n"
        "  return hello(user.name);\n"
        "}\n"
    )
    entities = ext.extract(code, "utils.tsx")
    assert len([e for e in entities if e.name == "User"]) == 1
    assert len([e for e in entities if e.name == "greet"]) == 1


def test_react_extractor_handles_imports(ext):
    """Import extraction should work identically to TypeScript."""
    code = (
        "import React from 'react';\n"
        "import { useState, useEffect } from 'react';\n"
        "import { Button } from './components';\n"
    )
    entities = ext.extract(code, "app.tsx")
    imports = [e for e in entities if e.entity_type == "import"]
    names = {e.name for e in imports}
    assert "React" in names
    assert "useState" in names
    assert "useEffect" in names
    assert "Button" in names


# ── Test Group 8: Complex Real-World Patterns ──────────────────────────


def test_full_react_component_file(ext):
    code = (
        "import React from 'react';\n"
        "import { useState, useCallback } from 'react';\n"
        "import { useAuth } from '../hooks/useAuth';\n"
        "import { Button } from '../components/Button';\n"
        "\n"
        "interface TodoListProps {\n"
        "  initialItems: string[];\n"
        "}\n"
        "\n"
        "const TodoList: FC<TodoListProps> = (props) => {\n"
        "  const items = useState(props.initialItems);\n"
        "  const user = useAuth();\n"
        "\n"
        "  const handleAdd = useCallback(addItem);\n"
        "\n"
        "  return (\n"
        "    <div>\n"
        "      <Heading>Todos</Heading>\n"
        "      <TodoItem text='item' />\n"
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
