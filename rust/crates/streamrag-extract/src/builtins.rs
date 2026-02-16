use once_cell::sync::Lazy;
use std::collections::HashSet;

// ── Rust ────────────────────────────────────────────────────────────────

pub static RUST_BUILTINS: Lazy<HashSet<&'static str>> = Lazy::new(|| {
    [
        "println", "eprintln", "print", "eprint", "dbg",
        "format", "write", "writeln",
        "vec", "panic", "todo", "unimplemented", "unreachable",
        "assert", "assert_eq", "assert_ne", "debug_assert",
        "cfg", "env", "include", "include_str", "include_bytes",
        "concat", "stringify", "line", "column", "file", "module_path",
        "bool", "char", "str", "i8", "i16", "i32", "i64", "i128", "isize",
        "u8", "u16", "u32", "u64", "u128", "usize", "f32", "f64",
        "Box", "Vec", "String", "Option", "Result",
        "Some", "None", "Ok", "Err",
        "Clone", "Copy", "Send", "Sync", "Sized", "Unpin",
        "Drop", "Default", "Debug", "Display",
        "Fn", "FnMut", "FnOnce",
        "Iterator", "IntoIterator", "ExactSizeIterator",
        "From", "Into", "TryFrom", "TryInto",
        "AsRef", "AsMut", "Borrow", "BorrowMut",
        "Eq", "PartialEq", "Ord", "PartialOrd", "Hash",
        "Add", "Sub", "Mul", "Div", "Rem", "Neg", "Not",
        "Deref", "DerefMut", "Index", "IndexMut",
        "Read", "Write", "Seek", "BufRead",
        "ToOwned", "ToString",
        "self", "Self", "crate", "super", "pub", "mod",
        "let", "mut", "const", "static", "ref", "move",
        "async", "await", "unsafe", "extern", "dyn",
        "true", "false",
        "std", "core", "alloc", "collections",
        "io", "fs", "path", "net", "sync", "thread",
        "fmt", "mem", "ptr", "ops", "iter", "num",
        "rc", "arc", "cell", "once",
        "HashMap", "HashSet", "BTreeMap", "BTreeSet", "VecDeque", "LinkedList",
        "Arc", "Rc", "Mutex", "RwLock", "Cell", "RefCell",
        "Pin", "Waker", "Future", "Poll",
        "Path", "PathBuf", "OsStr", "OsString",
        "Cow", "PhantomData",
    ].iter().copied().collect()
});

pub static RUST_COMMON_METHODS: Lazy<HashSet<&'static str>> = Lazy::new(|| {
    [
        "new", "default", "clone", "to_string", "to_owned",
        "unwrap", "expect", "unwrap_or", "unwrap_or_else", "unwrap_or_default",
        "is_some", "is_none", "is_ok", "is_err",
        "map", "and_then", "or_else", "map_err", "ok", "err",
        "as_ref", "as_mut", "as_str", "as_bytes", "as_slice",
        "into", "from", "try_into", "try_from",
        "iter", "into_iter", "iter_mut",
        "collect", "filter", "fold", "for_each", "any", "all",
        "find", "position", "enumerate", "zip", "chain", "take", "skip",
        "len", "is_empty", "contains", "push", "pop", "insert", "remove",
        "get", "get_mut", "entry", "or_insert", "or_default",
        "read", "write", "flush", "close",
        "lock", "unlock", "try_lock",
        "fmt", "eq", "ne", "cmp", "partial_cmp", "hash",
        "with_capacity", "capacity", "reserve", "shrink_to_fit",
        "extend", "drain", "retain", "clear", "truncate",
        "join", "split", "trim", "starts_with", "ends_with", "replace",
        "borrow", "borrow_mut", "deref", "deref_mut",
        "display", "debug",
    ].iter().copied().collect()
});
