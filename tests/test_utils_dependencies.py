"""Unit tests for backyard.utils.dependencies."""

from __future__ import annotations

import json
import datetime
from unittest.mock import patch, MagicMock

import backyard.utils.dependencies as dependencies_module
from backyard.utils.dependencies import (
    _clear_module_mapping_cache,
    detect_dependencies,
    load_module_mapping,
    STD_LIB,
)


class TestStdLib:
    def test_known_stdlib_modules(self):
        assert "os" in STD_LIB
        assert "sys" in STD_LIB
        assert "json" in STD_LIB
        assert "math" in STD_LIB
        assert "typing" in STD_LIB

    def test_unknown_non_stdlib(self):
        assert "numpy" not in STD_LIB
        assert "requests" not in STD_LIB
        assert "flask" not in STD_LIB


class TestDetectDependencies:
    def test_detects_simple_import(self):
        mapping = {"numpy": "numpy"}
        code = "import numpy"
        result = detect_dependencies(code, mapping)
        assert result == ["numpy"]

    def test_detects_from_import(self):
        mapping = {"numpy": "numpy"}
        code = "from numpy import array"
        result = detect_dependencies(code, mapping)
        assert result == ["numpy"]

    def test_filters_stdlib(self):
        mapping = {}
        code = "import os, sys, json"
        result = detect_dependencies(code, mapping)
        assert result == []

    def test_uses_module_mapping(self):
        mapping = {"sklearn": "scikit-learn"}
        code = "import sklearn"
        result = detect_dependencies(code, mapping)
        assert result == ["scikit-learn"]

    def test_handles_syntax_error(self):
        mapping = {}
        code = "invalid syntax {{{"
        result = detect_dependencies(code, mapping)
        assert result == []

    def test_detects_submodule_import(self):
        mapping = {"matplotlib": "matplotlib"}
        code = "import matplotlib.pyplot"
        result = detect_dependencies(code, mapping)
        assert result == ["matplotlib"]

    def test_from_import_submodule(self):
        mapping = {"bs4": "beautifulsoup4"}
        code = "from bs4 import BeautifulSoup"
        result = detect_dependencies(code, mapping)
        assert result == ["beautifulsoup4"]

    def test_multiple_imports(self):
        mapping = {"numpy": "numpy", "pandas": "pandas", "os": "os"}
        code = "import numpy\nimport pandas\nimport os"
        result = detect_dependencies(code, mapping)
        assert result == ["numpy", "pandas"]

    def test_sorted_output(self):
        mapping = {"zoo": "zoo", "alpha": "alpha"}
        code = "import zoo\nimport alpha"
        result = detect_dependencies(code, mapping)
        assert result == ["alpha", "zoo"]

    def test_empty_code(self):
        assert detect_dependencies("", {}) == []

    def test_no_imports(self):
        code = "x = 42\nprint(x)"
        assert detect_dependencies(code, {}) == []


class TestLoadModuleMapping:
    def setup_method(self) -> None:
        _clear_module_mapping_cache()

    def test_loads_mapping_successfully(self, tmp_path):
        mapping_data = {
            "_metadata": {
                "date_fetched": datetime.datetime.now(
                    datetime.timezone.utc
                ).isoformat(),
            },
            "mapping": {"numpy": "numpy", "pandas": "pandas"},
        }
        mapping_file = tmp_path / "module_mapping.json"
        mapping_file.write_text(json.dumps(mapping_data))

        with patch(
            "backyard.utils.dependencies.files",
            return_value=MagicMock(
                joinpath=MagicMock(return_value=mapping_file),
                __fspath__=lambda: str(mapping_file),
            ),
        ):
            result = load_module_mapping()
        assert result == {"numpy": "numpy", "pandas": "pandas"}

    def test_returns_empty_on_file_not_found(self):
        mock_mapping_file = MagicMock()
        mock_mapping_file.open = MagicMock(side_effect=FileNotFoundError)
        mock_resources = MagicMock()
        mock_resources.joinpath = MagicMock(return_value=mock_mapping_file)
        with patch(
            "backyard.utils.dependencies.files",
            return_value=mock_resources,
        ):
            assert load_module_mapping() == {}

    def test_returns_empty_on_invalid_json(self, tmp_path):
        mapping_file = tmp_path / "module_mapping.json"
        mapping_file.write_text("not json")

        with patch(
            "backyard.utils.dependencies.files",
            return_value=MagicMock(joinpath=MagicMock(return_value=mapping_file)),
        ):
            result = load_module_mapping()
        assert result == {}

    def test_returns_empty_when_mapping_missing_key(self, tmp_path):
        mapping_data = {
            "_metadata": {
                "date_fetched": datetime.datetime.now(
                    datetime.timezone.utc
                ).isoformat(),
            },
        }
        mapping_file = tmp_path / "module_mapping.json"
        mapping_file.write_text(json.dumps(mapping_data))

        with patch(
            "backyard.utils.dependencies.files",
            return_value=MagicMock(joinpath=MagicMock(return_value=mapping_file)),
        ):
            result = load_module_mapping()
        assert result == {}


class TestModuleMappingCache:
    """Test that load_module_mapping caches results in memory."""

    def test_cache_returns_same_dict_on_second_call(self, tmp_path):
        _clear_module_mapping_cache()
        mapping_data = {
            "_metadata": {
                "date_fetched": datetime.datetime.now(
                    datetime.timezone.utc
                ).isoformat(),
            },
            "mapping": {"mypkg": "mypkg"},
        }
        mapping_file = tmp_path / "module_mapping.json"
        mapping_file.write_text(json.dumps(mapping_data))

        with patch(
            "backyard.utils.dependencies.files",
            return_value=MagicMock(joinpath=MagicMock(return_value=mapping_file)),
        ):
            first = load_module_mapping()
            second = load_module_mapping()
            assert first is second
            assert first == {"mypkg": "mypkg"}

    def test_cache_returns_stale_data_on_read_error(self, tmp_path):
        _clear_module_mapping_cache()
        mapping_data = {
            "_metadata": {
                "date_fetched": datetime.datetime.now(
                    datetime.timezone.utc
                ).isoformat(),
            },
            "mapping": {"keep": "keep"},
        }
        mapping_file = tmp_path / "module_mapping.json"
        mapping_file.write_text(json.dumps(mapping_data))

        with patch(
            "backyard.utils.dependencies.files",
            return_value=MagicMock(joinpath=MagicMock(return_value=mapping_file)),
        ):
            first = load_module_mapping()
            assert first == {"keep": "keep"}

            mapping_file.unlink()
            second = load_module_mapping()
            assert second == {"keep": "keep"}


class TestDetectDependenciesWithAstTree:
    """Test that detect_dependencies uses a pre-parsed AST when provided."""

    def test_uses_provided_ast_tree(self):
        import ast

        mapping = {"numpy": "numpy"}
        code = "import numpy"
        tree = ast.parse(code)
        result = detect_dependencies(code, mapping, ast_tree=tree)
        assert result == ["numpy"]

    def test_avoids_reparse_with_valid_ast(self):
        import ast

        mapping = {"pandas": "pandas"}
        code = "import pandas"
        tree = ast.parse(code)
        bad_code = "this is not valid python {{{"
        result = detect_dependencies(bad_code, mapping, ast_tree=tree)
        assert result == ["pandas"]

    def test_detects_from_import_with_ast(self):
        import ast

        mapping = {"sklearn": "scikit-learn"}
        code = "from sklearn import ensemble"
        tree = ast.parse(code)
        result = detect_dependencies(code, mapping, ast_tree=tree)
        assert result == ["scikit-learn"]

    def test_filters_stdlib_with_ast(self):
        import ast

        mapping = {}
        code = "import os, sys, json"
        tree = ast.parse(code)
        result = detect_dependencies(code, mapping, ast_tree=tree)
        assert result == []

    def test_parses_when_ast_tree_is_none(self):
        mapping = {"numpy": "numpy"}
        code = "import numpy"
        result = detect_dependencies(code, mapping, ast_tree=None)
        assert result == ["numpy"]


class TestStaleMappingRefresh:
    """Stale mapping refreshes must be opt-in and never block the caller."""

    def setup_method(self) -> None:
        _clear_module_mapping_cache()
        dependencies_module._MAPPING_REFRESH_IN_FLIGHT = False

    def teardown_method(self) -> None:
        _clear_module_mapping_cache()
        dependencies_module._MAPPING_REFRESH_IN_FLIGHT = False

    def _write_mapping(self, tmp_path, *, weeks_old: int) -> "MagicMock":
        fetched = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(
            weeks=weeks_old
        )
        mapping_data = {
            "_metadata": {"date_fetched": fetched.isoformat()},
            "mapping": {"sklearn": "scikit-learn"},
        }
        mapping_file = tmp_path / "module_mapping.json"
        mapping_file.write_text(json.dumps(mapping_data))
        return MagicMock(joinpath=MagicMock(return_value=mapping_file))

    def test_stale_mapping_returns_data_and_triggers_background_refresh(
        self, tmp_path, monkeypatch
    ):
        monkeypatch.setenv("BACKYARD_REFRESH_MODULE_MAPPING", "1")
        refreshes: list[bool] = []
        monkeypatch.setattr(
            dependencies_module,
            "_refresh_mapping_in_background",
            lambda: refreshes.append(True),
        )

        resources = self._write_mapping(tmp_path, weeks_old=4)
        with patch("backyard.utils.dependencies.files", return_value=resources):
            result = load_module_mapping()

        # Stale data is served immediately; the refresh is deferred.
        assert result == {"sklearn": "scikit-learn"}
        assert refreshes == [True]

    def test_stale_mapping_does_not_refresh_when_disabled(self, tmp_path, monkeypatch):
        monkeypatch.delenv("BACKYARD_REFRESH_MODULE_MAPPING", raising=False)
        refreshes: list[bool] = []
        monkeypatch.setattr(
            dependencies_module,
            "_refresh_mapping_in_background",
            lambda: refreshes.append(True),
        )

        resources = self._write_mapping(tmp_path, weeks_old=4)
        with patch("backyard.utils.dependencies.files", return_value=resources):
            result = load_module_mapping()

        assert result == {"sklearn": "scikit-learn"}
        assert refreshes == []

    def test_fresh_mapping_never_refreshes(self, tmp_path, monkeypatch):
        monkeypatch.setenv("BACKYARD_REFRESH_MODULE_MAPPING", "1")
        refreshes: list[bool] = []
        monkeypatch.setattr(
            dependencies_module,
            "_refresh_mapping_in_background",
            lambda: refreshes.append(True),
        )

        resources = self._write_mapping(tmp_path, weeks_old=0)
        with patch("backyard.utils.dependencies.files", return_value=resources):
            load_module_mapping()

        assert refreshes == []

    def test_run_mapping_refresh_updates_cache_and_clears_flag(self, monkeypatch):
        dependencies_module._MAPPING_REFRESH_IN_FLIGHT = True
        monkeypatch.setattr(
            dependencies_module,
            "fetch_mapping",
            lambda return_mapping=False: {"a": "b"},
        )

        dependencies_module._run_mapping_refresh()

        assert dependencies_module._MODULE_MAPPING_CACHE == {"a": "b"}
        assert dependencies_module._MAPPING_REFRESH_IN_FLIGHT is False

    def test_background_refresh_is_deduplicated(self, monkeypatch):
        started: list[object] = []

        class _FakeThread:
            def __init__(self, target, name, daemon):
                started.append(target)

            def start(self) -> None:
                # Deliberately do not run the worker; we only assert the guard.
                pass

        monkeypatch.setattr(dependencies_module.threading, "Thread", _FakeThread)

        dependencies_module._refresh_mapping_in_background()
        dependencies_module._refresh_mapping_in_background()

        assert len(started) == 1
