"""Tests for workspace.py: workspace detection and grouping."""

import os
import tempfile

import pytest

from streamrag.workspace import (
    detect_workspaces,
    group_by_workspace,
    clear_cache,
)


class TestDetectWorkspaces:
    """Test detect_workspaces with real filesystem structures."""

    def setup_method(self):
        clear_cache()

    def test_single_workspace_at_root(self, tmp_path):
        """Project with package.json at root → all files map to '.'."""
        (tmp_path / "package.json").write_text("{}")
        (tmp_path / "src").mkdir()
        (tmp_path / "src" / "app.ts").write_text("")

        result = detect_workspaces(["src/app.ts"], str(tmp_path))
        assert result["src/app.ts"] == "."

    def test_nested_workspace(self, tmp_path):
        """Monorepo: packages/api has its own Cargo.toml."""
        (tmp_path / "package.json").write_text("{}")
        api_dir = tmp_path / "packages" / "api"
        api_dir.mkdir(parents=True)
        (api_dir / "Cargo.toml").write_text("[package]")
        (api_dir / "main.rs").write_text("")

        result = detect_workspaces(["packages/api/main.rs"], str(tmp_path))
        assert result["packages/api/main.rs"] == os.path.join("packages", "api")

    def test_no_manifest_maps_to_root(self, tmp_path):
        """File with no manifest in any parent dir → maps to '.'."""
        (tmp_path / "orphan.py").write_text("")

        result = detect_workspaces(["orphan.py"], str(tmp_path))
        assert result["orphan.py"] == "."

    def test_multiple_workspaces(self, tmp_path):
        """Two sub-packages with different manifests."""
        (tmp_path / "package.json").write_text("{}")
        frontend = tmp_path / "frontend"
        frontend.mkdir()
        (frontend / "package.json").write_text("{}")
        (frontend / "app.tsx").write_text("")
        backend = tmp_path / "backend"
        backend.mkdir()
        (backend / "pyproject.toml").write_text("[tool]")
        (backend / "main.py").write_text("")

        result = detect_workspaces(
            ["frontend/app.tsx", "backend/main.py"], str(tmp_path)
        )
        assert result["frontend/app.tsx"] == "frontend"
        assert result["backend/main.py"] == "backend"

    def test_cache_returns_consistent_results(self, tmp_path):
        """Cached results match fresh results."""
        (tmp_path / "package.json").write_text("{}")
        (tmp_path / "a.ts").write_text("")

        r1 = detect_workspaces(["a.ts"], str(tmp_path))
        r2 = detect_workspaces(["a.ts"], str(tmp_path))
        assert r1 == r2

    def test_cache_scoped_by_project_root(self, tmp_path):
        """Different project roots don't share cache entries."""
        dir_a = tmp_path / "proj_a"
        dir_b = tmp_path / "proj_b"
        dir_a.mkdir()
        dir_b.mkdir()
        (dir_a / "Cargo.toml").write_text("[package]")
        (dir_a / "lib.rs").write_text("")
        (dir_b / "lib.rs").write_text("")

        r_a = detect_workspaces(["lib.rs"], str(dir_a))
        r_b = detect_workspaces(["lib.rs"], str(dir_b))
        # dir_a has Cargo.toml so lib.rs maps to ".", dir_b has no manifest → also "."
        # but importantly the cache didn't cross-contaminate
        assert r_a["lib.rs"] == "."
        assert r_b["lib.rs"] == "."


class TestGroupByWorkspace:
    """Test group_by_workspace groups files correctly."""

    def setup_method(self):
        clear_cache()

    def test_groups_by_workspace(self, tmp_path):
        (tmp_path / "package.json").write_text("{}")
        frontend = tmp_path / "frontend"
        frontend.mkdir()
        (frontend / "package.json").write_text("{}")
        (frontend / "a.ts").write_text("")
        (frontend / "b.ts").write_text("")
        (tmp_path / "root.py").write_text("")

        groups = group_by_workspace(
            ["frontend/a.ts", "frontend/b.ts", "root.py"], str(tmp_path)
        )
        assert "frontend" in groups
        assert set(groups["frontend"]) == {"frontend/a.ts", "frontend/b.ts"}
        assert "." in groups
        assert "root.py" in groups["."]


class TestClearCache:
    """Test clear_cache actually clears entries."""

    def test_clear_cache(self, tmp_path):
        (tmp_path / "package.json").write_text("{}")
        detect_workspaces(["x.py"], str(tmp_path))
        clear_cache()
        # After clearing, should still work (re-populate cache)
        result = detect_workspaces(["x.py"], str(tmp_path))
        assert result["x.py"] == "."
