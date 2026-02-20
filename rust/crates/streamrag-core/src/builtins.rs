use once_cell::sync::Lazy;
use std::collections::HashSet;

/// Python built-in names that should not be resolved as cross-file dependencies.
pub static BUILTINS: Lazy<HashSet<&'static str>> = Lazy::new(|| {
    [
        // Keywords / constants
        "self", "cls", "None", "True", "False",
        // Built-in functions
        "print", "len", "range", "str", "int", "float", "bool", "list", "dict",
        "set", "tuple", "type", "isinstance", "issubclass", "super", "property",
        "staticmethod", "classmethod", "enumerate", "zip", "map", "filter",
        "sorted", "reversed", "any", "all", "min", "max", "sum", "abs",
        "open", "input", "repr", "hash", "id", "dir", "vars", "getattr",
        "setattr", "hasattr", "delattr", "callable", "iter", "next", "hex",
        "oct", "bin", "ord", "chr", "format", "round", "pow", "divmod",
        "object", "Exception", "ValueError", "TypeError", "KeyError",
        "IndexError", "AttributeError", "RuntimeError", "StopIteration",
        "NotImplementedError", "OSError", "IOError", "FileNotFoundError",
        "ImportError", "NameError", "ZeroDivisionError", "AssertionError",
        "SyntaxError", "ConnectionError", "TimeoutError", "PermissionError",
        "FileExistsError", "ModuleNotFoundError", "SystemExit",
        "KeyboardInterrupt", "MemoryError",
        "bytes", "bytearray", "frozenset",
        "breakpoint", "compile", "eval", "exec", "globals", "locals",
        "__import__", "__name__", "__file__", "__init__",
        // typing module names (pseudo-builtins)
        "Dict", "List", "Set", "Tuple", "Any", "Optional", "Union", "Type",
        "Callable", "Iterable", "Iterator", "Generator", "Coroutine",
        "Awaitable", "Sequence", "Mapping", "MutableMapping",
        "ClassVar", "Final", "Literal", "TypeVar", "Generic", "Protocol",
        "NamedTuple", "TypedDict", "Pattern", "Match",
        // stdlib type names commonly used as receivers
        "Path", "Decimal", "Enum",
    ]
    .iter()
    .copied()
    .collect()
});

/// Common method names on built-in types that create false cross-file edges.
pub static COMMON_ATTR_METHODS: Lazy<HashSet<&'static str>> = Lazy::new(|| {
    [
        // dict/set/list methods
        "get", "set", "add", "pop", "push", "put",
        "append", "extend", "insert", "remove", "clear", "copy", "update",
        "keys", "values", "items", "setdefault",
        // string methods
        "format", "strip", "rstrip", "lstrip", "split", "join",
        "replace", "find", "index", "count", "startswith", "endswith",
        "encode", "decode", "lower", "upper", "title", "capitalize",
        // file/io methods
        "read", "write", "close", "flush", "seek",
        // sequence methods
        "sort", "reverse",
        // async/generator methods
        "send", "throw",
        // logging methods
        "debug", "info", "warning", "error", "critical", "exception",
        // HTTP/request methods
        "raise_for_status", "post", "patch", "delete", "head", "options",
        // DB/ORM methods
        "execute", "fetchone", "fetchall", "fetchmany", "commit", "rollback",
        "select", "where", "filter", "order_by", "group_by", "limit", "offset",
        "eq", "ne", "gt", "lt", "gte", "lte", "like", "ilike",
        "table", "upsert",
        // serialization methods
        "dumps", "loads", "model_dump", "model_validate", "dict", "json",
        // datetime methods
        "isoformat", "strftime", "strptime", "timestamp", "date", "time",
        "now", "utcnow", "today", "fromtimestamp", "fromisoformat",
        // testing methods
        "get_json", "assert_called", "assert_called_once", "assert_called_with",
        "assert_not_called", "assert_called_once_with",
        // path methods
        "exists", "mkdir", "rmdir", "unlink", "rename", "resolve",
        "is_file", "is_dir", "iterdir", "glob", "stat",
        // misc common methods
        "run", "start", "stop", "wait", "sleep", "acquire", "release",
        "match", "search", "sub", "findall",
        "invoke", "dispatch", "emit", "listen",
        // logging extras
        "isEnabledFor", "setLevel", "addHandler", "removeHandler",
        // executor/pool methods
        "shutdown", "submit", "map_async",
        // Flask/Quart methods
        "register_blueprint", "before_request", "after_request",
        "teardown_appcontext",
    ]
    .iter()
    .copied()
    .collect()
});

/// Python standard library top-level module names.
pub static STDLIB_MODULES: Lazy<HashSet<&'static str>> = Lazy::new(|| {
    [
        "abc", "argparse", "array", "ast", "asyncio", "atexit",
        "base64", "binascii", "bisect", "builtins",
        "calendar", "cgi", "cgitb", "codecs", "collections", "colorsys",
        "compileall", "concurrent", "configparser", "contextlib", "contextvars",
        "copy", "copyreg", "csv", "ctypes", "curses",
        "dataclasses", "datetime", "dbm", "decimal", "difflib", "dis",
        "distutils", "doctest",
        "email", "encodings", "enum", "errno",
        "faulthandler", "fcntl", "filecmp", "fileinput", "fnmatch",
        "fractions", "ftplib", "functools",
        "gc", "getpass", "gettext", "glob", "grp", "gzip",
        "hashlib", "heapq", "hmac", "html", "http",
        "imaplib", "importlib", "inspect", "io", "ipaddress", "itertools",
        "json",
        "keyword",
        "linecache", "locale", "logging", "lzma",
        "mailbox", "math", "mimetypes", "mmap", "multiprocessing",
        "netrc", "numbers",
        "operator", "os", "ossaudiodev",
        "pathlib", "pdb", "pickle", "pickletools", "pipes", "pkgutil",
        "platform", "plistlib", "poplib", "posixpath", "pprint",
        "profile", "pstats", "pty", "pwd", "py_compile", "pydoc",
        "queue",
        "random", "re", "readline", "reprlib", "resource", "rlcompleter",
        "runpy",
        "sched", "secrets", "select", "selectors", "shelve", "shlex",
        "shutil", "signal", "site", "smtplib", "socket", "socketserver",
        "sqlite3", "ssl", "stat", "statistics", "string", "stringprep",
        "struct", "subprocess", "sunau", "symtable", "sys", "sysconfig",
        "syslog",
        "tabnanny", "tarfile", "tempfile", "termios", "test", "textwrap",
        "threading", "time", "timeit", "tkinter", "token", "tokenize",
        "tomllib", "trace", "traceback", "tracemalloc", "tty", "turtle",
        "types", "typing",
        "unicodedata", "unittest", "urllib", "uuid",
        "venv",
        "warnings", "wave", "weakref", "webbrowser",
        "xml", "xmlrpc",
        "zipfile", "zipimport", "zlib",
        // Common third-party that will never be in a project graph
        "_thread", "_io", "_collections_abc",
    ]
    .iter()
    .copied()
    .collect()
});

/// Common third-party packages whose calls should never be counted as
/// unresolved cross-file dependencies.
pub static KNOWN_EXTERNAL_PACKAGES: Lazy<HashSet<&'static str>> = Lazy::new(|| {
    [
        "aiohttp", "aiofiles", "aiomysql", "aiopg", "aiosqlite",
        "anthropic", "anyio", "asgiref",
        "bcrypt", "beautifulsoup4", "boto3", "botocore",
        "celery", "certifi", "cffi", "charset_normalizer", "click",
        "colorama", "cryptography",
        "databases", "django", "docker", "dotenv",
        "e2b_code_interpreter", "elasticsearch",
        "faker", "fastapi", "flask", "freezegun",
        "gevent", "google", "grpc", "gunicorn",
        "httpcore", "httpx", "hypercorn",
        "jinja2",
        "kombu",
        "langchain", "langchain_core", "langchain_community", "langgraph",
        "litellm", "loguru",
        "marshmallow", "motor", "msgpack", "mypy",
        "numpy",
        "openai",
        "pandas", "paramiko", "pillow", "psycopg2", "pydantic",
        "pymongo", "pytest", "pytz",
        "quart",
        "redis", "requests", "respx", "rich", "ruff",
        "scipy", "sendgrid", "sentry_sdk", "setuptools", "sklearn", "sniffio",
        "sqlalchemy", "starlette", "stripe", "supabase",
        "tenacity", "toml", "torch", "tortoise", "tqdm", "transformers",
        "trio", "twilio",
        "ujson", "uvicorn", "uvloop",
        "websockets",
        "yaml",
    ]
    .iter()
    .copied()
    .collect()
});

/// Node.js built-in modules (for TS/JS external detection).
pub static NODE_STDLIB_MODULES: Lazy<HashSet<&'static str>> = Lazy::new(|| {
    [
        "assert", "async_hooks", "buffer", "child_process", "cluster",
        "console", "constants", "crypto", "dgram", "diagnostics_channel",
        "dns", "domain", "events", "fs", "http", "http2", "https",
        "inspector", "module", "net", "os", "path", "perf_hooks",
        "process", "punycode", "querystring", "readline", "repl",
        "stream", "string_decoder", "sys", "timers", "tls", "trace_events",
        "tty", "url", "util", "v8", "vm", "wasi", "worker_threads", "zlib",
    ]
    .iter()
    .copied()
    .collect()
});

/// Common Rust crates that should never be resolved as cross-file dependencies.
pub static KNOWN_RUST_CRATES: Lazy<HashSet<&'static str>> = Lazy::new(|| {
    [
        "std", "core", "alloc",
        "anyhow", "async_trait", "chrono", "clap", "env_logger",
        "futures", "hex", "hyper", "itertools", "log",
        "once_cell", "rand", "regex", "reqwest", "rmpv",
        "serde", "serde_json", "sha2", "thiserror", "tokio",
        "tower", "tracing", "uuid",
    ]
    .iter()
    .copied()
    .collect()
});

/// Java external package prefixes.
pub const JAVA_EXTERNAL_PREFIXES: &[&str] = &[
    "java.", "javax.", "org.junit", "org.mockito", "org.slf4j",
    "org.apache.", "org.springframework.", "com.google.", "com.fasterxml.",
    "org.msgpack.", "com.github.javaparser.",
];

/// Patterns for framework/test methods excluded from dead code detection.
pub const FRAMEWORK_DEAD_CODE_PATTERNS: &[&str] = &["test_", "visit_", "setUp", "tearDown"];

/// All file extensions supported by the extractor registry.
pub const SUPPORTED_EXTENSIONS: &[&str] = &[
    ".py", ".pyi", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs",
    ".rs", ".cpp", ".cc", ".cxx", ".hpp", ".hh", ".hxx", ".h",
    ".c", ".java",
];

/// Check if a file path looks like a test file (multi-language patterns).
pub fn is_test_file(path: &str) -> bool {
    let normalized = path.replace('\\', "/");
    let basename = normalized
        .rsplit('/')
        .next()
        .unwrap_or(&normalized);

    // Python patterns
    if basename.starts_with("test_") || basename.ends_with("_test.py") {
        return true;
    }

    // JS/TS patterns
    for suffix in &[
        ".test.ts", ".spec.ts", ".test.tsx", ".spec.tsx",
        ".test.js", ".spec.js", ".test.jsx", ".spec.jsx",
        ".test.mjs", ".spec.mjs",
    ] {
        if basename.ends_with(suffix) {
            return true;
        }
    }

    // Rust patterns
    if basename.ends_with("_test.rs") {
        return true;
    }

    // Java patterns
    if basename.ends_with("Test.java") || basename.ends_with("Tests.java") {
        return true;
    }

    // C/C++ patterns
    for suffix in &[
        "_test.cpp", "_test.cc", "_test.cxx", "_test.c",
        "_test.hpp", "_test.h",
    ] {
        if basename.ends_with(suffix) {
            return true;
        }
    }

    // C/C++ test_ prefix
    if basename.starts_with("test_") && (
        basename.ends_with(".c") || basename.ends_with(".cpp") ||
        basename.ends_with(".cc") || basename.ends_with(".cxx")
    ) {
        return true;
    }

    // Directory-based detection (all languages)
    normalized
        .split('/')
        .any(|p| matches!(p, "tests" | "test" | "testing" | "__tests__" | "spec"))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_builtins_contains_expected() {
        assert!(BUILTINS.contains("print"));
        assert!(BUILTINS.contains("self"));
        assert!(BUILTINS.contains("ValueError"));
        assert!(!BUILTINS.contains("my_function"));
    }

    #[test]
    fn test_common_attr_methods_contains_expected() {
        assert!(COMMON_ATTR_METHODS.contains("get"));
        assert!(COMMON_ATTR_METHODS.contains("append"));
        assert!(COMMON_ATTR_METHODS.contains("execute"));
        assert!(!COMMON_ATTR_METHODS.contains("my_method"));
    }

    #[test]
    fn test_stdlib_modules_contains_expected() {
        assert!(STDLIB_MODULES.contains("os"));
        assert!(STDLIB_MODULES.contains("json"));
        assert!(STDLIB_MODULES.contains("asyncio"));
        assert!(!STDLIB_MODULES.contains("my_module"));
    }

    #[test]
    fn test_known_external_packages() {
        assert!(KNOWN_EXTERNAL_PACKAGES.contains("fastapi"));
        assert!(KNOWN_EXTERNAL_PACKAGES.contains("numpy"));
        assert!(!KNOWN_EXTERNAL_PACKAGES.contains("my_package"));
    }

    #[test]
    fn test_supported_extensions() {
        assert!(SUPPORTED_EXTENSIONS.contains(&".py"));
        assert!(SUPPORTED_EXTENSIONS.contains(&".rs"));
        assert!(SUPPORTED_EXTENSIONS.contains(&".java"));
        assert!(!SUPPORTED_EXTENSIONS.contains(&".go"));
    }

    #[test]
    fn test_is_test_file_python() {
        assert!(is_test_file("test_foo.py"));
        assert!(is_test_file("foo_test.py"));
        assert!(is_test_file("src/test_bar.py"));
        assert!(!is_test_file("foo.py"));
    }

    #[test]
    fn test_is_test_file_js_ts() {
        assert!(is_test_file("foo.test.ts"));
        assert!(is_test_file("foo.spec.tsx"));
        assert!(is_test_file("bar.test.js"));
        assert!(!is_test_file("foo.ts"));
    }

    #[test]
    fn test_is_test_file_rust() {
        assert!(is_test_file("graph_test.rs"));
        assert!(!is_test_file("graph.rs"));
    }

    #[test]
    fn test_is_test_file_java() {
        assert!(is_test_file("FooTest.java"));
        assert!(is_test_file("FooTests.java"));
        assert!(!is_test_file("Foo.java"));
    }

    #[test]
    fn test_is_test_file_c_cpp() {
        assert!(is_test_file("graph_test.cpp"));
        assert!(is_test_file("graph_test.c"));
        assert!(is_test_file("test_graph.c"));
        assert!(!is_test_file("graph.cpp"));
    }

    #[test]
    fn test_is_test_file_directory() {
        assert!(is_test_file("tests/foo.py"));
        assert!(is_test_file("src/test/Bar.java"));
        assert!(is_test_file("src/__tests__/foo.ts"));
        assert!(is_test_file("spec/foo.js"));
        assert!(!is_test_file("src/foo.py"));
    }

    #[test]
    fn test_is_test_file_windows_path() {
        assert!(is_test_file("tests\\foo.py"));
        assert!(is_test_file("src\\test\\Bar.java"));
    }
}
