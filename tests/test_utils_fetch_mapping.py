"""Unit tests for backyard.utils.fetch_mapping."""

from __future__ import annotations

import json
from contextlib import contextmanager

import pytest

from backyard.utils.fetch_mapping import (
    FETCH_TIMEOUT_SECONDS,
    fetch_mapping,
    parse_mapping_source,
)

SAMPLE_SOURCE = """
from __future__ import annotations


def module_name_to_pypi_name() -> dict[str, str]:
    return {
        "numpy": "numpy",
        "sklearn": "scikit-learn",
        "PIL": "Pillow",
    }
"""


class TestParseMappingSource:
    def test_parses_mapping_literal(self):
        assert parse_mapping_source(SAMPLE_SOURCE) == {
            "numpy": "numpy",
            "sklearn": "scikit-learn",
            "PIL": "Pillow",
        }

    def test_never_executes_source(self):
        """Code around the returned literal must not be executed."""
        source = """
def module_name_to_pypi_name() -> dict[str, str]:
    raise RuntimeError("this must never run")
    return {"sklearn": "scikit-learn"}
"""
        assert parse_mapping_source(source) == {"sklearn": "scikit-learn"}

    def test_raises_when_mapping_missing(self):
        with pytest.raises(ValueError):
            parse_mapping_source("def other() -> None:\n    pass\n")

    def test_raises_on_invalid_python(self):
        with pytest.raises(ValueError):
            parse_mapping_source("this is not valid python {{{")

    def test_falls_back_to_any_returned_dict(self):
        source = """
def renamed_function() -> dict[str, str]:
    return {"numpy": "numpy"}
"""
        assert parse_mapping_source(source) == {"numpy": "numpy"}


class TestFetchMapping:
    def test_downloads_parses_and_writes_without_executing(self, monkeypatch, tmp_path):
        source = """
def module_name_to_pypi_name() -> dict[str, str]:
    raise RuntimeError("this must never run")
    return {"sklearn": "scikit-learn"}
"""
        written = tmp_path / "module_mapping.json"
        calls: dict[str, object] = {}

        class _FakeResponse:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self) -> bytes:
                return source.encode("utf-8")

        def fake_urlopen(url: str, timeout: float | None = None):
            calls["url"] = url
            calls["timeout"] = timeout
            return _FakeResponse()

        @contextmanager
        def fake_as_file(_resource):
            yield written

        monkeypatch.setattr(
            "backyard.utils.fetch_mapping.urllib.request.urlopen", fake_urlopen
        )
        monkeypatch.setattr("backyard.utils.fetch_mapping.as_file", fake_as_file)
        monkeypatch.setattr("backyard.utils.fetch_mapping.mapping_file", written)

        result = fetch_mapping(return_mapping=True)

        assert result == {"sklearn": "scikit-learn"}
        assert calls["timeout"] == FETCH_TIMEOUT_SECONDS
        data = json.loads(written.read_text())
        assert data["mapping"] == {"sklearn": "scikit-learn"}
        assert "date_fetched" in data["_metadata"]

    def test_returns_none_when_download_fails(self, monkeypatch):
        def failing_urlopen(url: str, timeout: float | None = None):
            raise OSError("network down")

        monkeypatch.setattr(
            "backyard.utils.fetch_mapping.urllib.request.urlopen", failing_urlopen
        )

        assert fetch_mapping(return_mapping=True) is None
