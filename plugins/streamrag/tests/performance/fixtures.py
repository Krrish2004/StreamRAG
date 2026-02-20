"""Fixtures for generating test codebases."""
import shutil
import tempfile
from pathlib import Path
from typing import List


def create_python_file(path: Path, name: str, num_functions: int = 5) -> None:
    """Create a Python file with a specified number of functions."""
    content = f'"""Module {name}."""\n\n'

    for i in range(num_functions):
        content += f'''
def function_{i}(arg1, arg2):
    """Function {i} in {name}."""
    result = arg1 + arg2
    return result

'''

    path.write_text(content)


def create_test_codebase(num_files: int = 100, lines_per_file: int = 100) -> Path:
    """Create a temporary Python codebase with the specified number of files.

    Args:
        num_files: Number of Python files to create
        lines_per_file: Number of lines per file (approximate, as functions_per_file)

    Returns:
        Path to the temporary directory containing the codebase
    """
    # Convert lines_per_file to functions (roughly 5 lines per function)
    functions_per_file = max(1, lines_per_file // 5)
    tmpdir = Path(tempfile.mkdtemp(prefix="streamrag_bench_"))

    # Create packages and modules
    for i in range(num_files):
        if i % 10 == 0 and i > 0:
            # Every 10 files, create a new package
            pkg_dir = tmpdir / f"package_{i // 10}"
            pkg_dir.mkdir(exist_ok=True)
            (pkg_dir / "__init__.py").write_text(f'"""Package {i // 10}."""\n')
            file_path = pkg_dir / f"module_{i}.py"
        else:
            file_path = tmpdir / f"module_{i}.py"

        create_python_file(file_path, f"module_{i}", functions_per_file)

    # Create an __init__.py at the root
    (tmpdir / "__init__.py").write_text('"""Test codebase."""\n')

    return tmpdir


# Keep old name as alias for backwards compatibility
create_python_codebase = create_test_codebase


def cleanup_test_codebase(tmpdir: Path) -> None:
    """Clean up a test codebase directory.

    Args:
        tmpdir: Path to the temporary directory to remove
    """
    if tmpdir and tmpdir.exists():
        shutil.rmtree(tmpdir)


def create_rust_file(path: Path, name: str, num_functions: int = 5) -> None:
    """Create a Rust file with a specified number of functions."""
    content = f"// Module {name}\n\n"

    for i in range(num_functions):
        content += f'''
pub fn function_{i}(arg1: i32, arg2: i32) -> i32 {{
    arg1 + arg2
}}

'''

    path.write_text(content)


def create_rust_codebase(num_files: int, functions_per_file: int = 5) -> Path:
    """Create a temporary Rust codebase with the specified number of files.

    Args:
        num_files: Number of Rust files to create
        functions_per_file: Number of functions per file

    Returns:
        Path to the temporary directory containing the codebase
    """
    tmpdir = Path(tempfile.mkdtemp(prefix="streamrag_bench_rust_"))

    # Create src directory
    src_dir = tmpdir / "src"
    src_dir.mkdir()

    # Create modules
    for i in range(num_files):
        file_path = src_dir / f"module_{i}.rs"
        create_rust_file(file_path, f"module_{i}", functions_per_file)

    # Create lib.rs with module declarations
    lib_content = "// Library root\n\n"
    for i in range(num_files):
        lib_content += f"pub mod module_{i};\n"
    (src_dir / "lib.rs").write_text(lib_content)

    # Create minimal Cargo.toml
    cargo_toml = """[package]
name = "benchmark_crate"
version = "0.1.0"
edition = "2021"

[dependencies]
"""
    (tmpdir / "Cargo.toml").write_text(cargo_toml)

    return tmpdir


def get_file_paths(directory: Path, extension: str = ".py") -> List[Path]:
    """Get all files with the specified extension in a directory.

    Args:
        directory: Directory to search
        extension: File extension to filter by

    Returns:
        List of file paths
    """
    return sorted(directory.rglob(f"*{extension}"))
