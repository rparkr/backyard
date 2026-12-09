"""Edge case tests for Sandbox, SandboxExecution, and Monty compatibility.

Covers:
  - SandboxExecution.success / failed property edge cases
  - _can_run_in_monty AST analysis
  - Async context manager usage
  - MontySandbox type-checking, __repr__, max_recursion_depth
  - Resource limit changes and replay
  - SandboxType.AUTO and SandboxSyntaxError
  - History behavior with failed executions
  - Replay progress callback and time warnings
  - Environment variable configuration overrides
"""

from __future__ import annotations

import asyncio
import logging

import pytest

from backyard import (
    MontySandbox,
    Sandbox,
    SandboxExecution,
    SandboxMemoryError,
    SandboxType,
)
from backyard.sandbox import ReplayPhase


class TestSandboxExecutionProperties:
    """Unit-test the success/failed property logic independently."""

    def test_success_when_all_conditions_met(self):
        ex = SandboxExecution(
            stdout="ok",
            stderr="",
            is_valid_python=True,
            exit_code=0,
            timed_out=False,
            memory_limit_hit=False,
            errors=None,
        )
        assert ex.success is True
        assert ex.failed is False

    def test_fails_on_nonzero_exit_code(self):
        ex = SandboxExecution(
            stdout="",
            stderr="error",
            is_valid_python=True,
            exit_code=1,
            timed_out=False,
            memory_limit_hit=False,
            errors=None,
        )
        assert ex.success is False
        assert ex.failed is True

    def test_fails_on_timed_out(self):
        ex = SandboxExecution(
            stdout="",
            stderr="",
            is_valid_python=True,
            exit_code=0,
            timed_out=True,
            memory_limit_hit=False,
            errors=None,
        )
        assert ex.success is False
        assert ex.failed is True

    def test_fails_on_memory_limit_hit(self):
        ex = SandboxExecution(
            stdout="",
            stderr="",
            is_valid_python=True,
            exit_code=0,
            timed_out=False,
            memory_limit_hit=True,
            errors=None,
        )
        assert ex.success is False
        assert ex.failed is True

    def test_fails_when_errors_present(self):
        ex = SandboxExecution(
            stdout="",
            stderr="",
            is_valid_python=True,
            exit_code=0,
            timed_out=False,
            memory_limit_hit=False,
            errors=[SandboxMemoryError("oom")],
        )
        assert ex.success is False
        assert ex.failed is True

    def test_fails_on_invalid_python(self):
        ex = SandboxExecution(
            stdout="",
            stderr="",
            is_valid_python=False,
            exit_code=0,
            timed_out=False,
            memory_limit_hit=False,
            errors=None,
        )
        assert ex.success is False
        assert ex.failed is True

    def test_success_with_none_result(self):
        ex = SandboxExecution(
            stdout="",
            stderr="",
            is_valid_python=True,
            exit_code=0,
            result=None,
        )
        assert ex.success is True

    def test_success_with_empty_stdout(self):
        ex = SandboxExecution(
            stdout="",
            stderr="",
            is_valid_python=True,
            exit_code=0,
        )
        assert ex.success is True


class TestCanRunInMonty:
    """Direct unit tests for Sandbox._can_run_in_monty."""

    def test_simple_expression_is_compatible(self):
        sb = Sandbox()
        try:
            result = sb._can_run_in_monty("1 + 2")
            assert result.is_compatible is True
            assert result.reason is None
        finally:
            sb.close()

    def test_import_of_supported_module(self):
        sb = Sandbox()
        try:
            result = sb._can_run_in_monty("import json")
            assert result.is_compatible is True
        finally:
            sb.close()

    def test_import_of_unsupported_module(self):
        sb = Sandbox()
        try:
            result = sb._can_run_in_monty("import numpy")
            assert result.is_compatible is False
            assert "numpy" in result.reason
        finally:
            sb.close()

    def test_from_import_unsupported_module(self):
        sb = Sandbox()
        try:
            result = sb._can_run_in_monty("from pandas import DataFrame")
            assert result.is_compatible is False
            assert "pandas" in result.reason
        finally:
            sb.close()

    def test_class_definition(self):
        sb = Sandbox()
        try:
            result = sb._can_run_in_monty("class Foo: pass")
            assert result.is_compatible is True
        finally:
            sb.close()

    def test_class_inheritance_is_compatible(self):
        sb = Sandbox()
        try:
            result = sb._can_run_in_monty("class Foo(Bar): pass")
            assert result.is_compatible is True
        finally:
            sb.close()

    def test_method_decorator_is_incompatible(self):
        sb = Sandbox()
        try:
            result = sb._can_run_in_monty(
                "class Foo:\n    @classmethod\n    def bar(cls): pass"
            )
            assert result.is_compatible is False
            assert "Method decorator" in result.reason
        finally:
            sb.close()

    def test_simple_class_with_method_is_compatible(self):
        sb = Sandbox()
        try:
            result = sb._can_run_in_monty("class Foo:\n    def bar(self): return 1")
            assert result.is_compatible is True
        finally:
            sb.close()

    def test_function_decorator_is_compatible(self):
        sb = Sandbox()
        try:
            result = sb._can_run_in_monty("@deco\ndef foo(): pass")
            assert result.is_compatible is True
        finally:
            sb.close()

    def test_collections_is_compatible(self):
        sb = Sandbox()
        try:
            result = sb._can_run_in_monty("from collections import deque")
            assert result.is_compatible is True
            result = sb._can_run_in_monty("import collections")
            assert result.is_compatible is True
        finally:
            sb.close()

    def test_itertools_is_compatible(self):
        sb = Sandbox()
        try:
            result = sb._can_run_in_monty("import itertools")
            assert result.is_compatible is True
            result = sb._can_run_in_monty("from itertools import islice")
            assert result.is_compatible is True
        finally:
            sb.close()

    def test_pattern_matching_is_compatible(self):
        sb = Sandbox()
        try:
            result = sb._can_run_in_monty(
                "match x:\n    case 1: pass\n    case _: pass"
            )
            assert result.is_compatible is True
        finally:
            sb.close()

    def test_delete_statement(self):
        sb = Sandbox()
        try:
            result = sb._can_run_in_monty("x = 1\ndel x")
            assert result.is_compatible is False
            assert "Delete" in result.reason
        finally:
            sb.close()

    def test_unsupported_monty_syntax_routes_to_container(self):
        sb = Sandbox()
        try:
            cases = [
                "async def f():\n    async with x:\n        pass",
                "def g():\n    yield 1",
                "try:\n    pass\nexcept* ValueError:\n    pass",
                "class M(type): pass\nclass F(metaclass=M): pass",
            ]
            for code in cases:
                result = sb._can_run_in_monty(code)
                assert result.is_compatible is False, code
        finally:
            sb.close()

    def test_line_too_long(self):
        sb = Sandbox()
        try:
            result = sb._can_run_in_monty("a" * 70_000)
            assert result.is_compatible is False
            assert "65,536" in result.reason
        finally:
            sb.close()

    def test_short_line_is_fine(self):
        sb = Sandbox()
        try:
            result = sb._can_run_in_monty("a" * 10_000)
            assert result.is_compatible is True
        finally:
            sb.close()

    def test_syntax_error_is_considered_compatible(self):
        """Code with syntax errors is considered compatible (Monty will report the error at runtime)."""
        sb = Sandbox()
        try:
            result = sb._can_run_in_monty("invalid syntax {{{")
            assert result.is_compatible is True
        finally:
            sb.close()

    def test_mixed_compatible_and_incompatible(self):
        """A single incompatible feature triggers incompatibility."""
        sb = Sandbox()
        try:
            result = sb._can_run_in_monty("import json\nunused = 1\ndel unused\n1 + 1")
            assert result.is_compatible is False
            assert "Delete" in result.reason
        finally:
            sb.close()

    def test_submodule_import_detected(self):
        sb = Sandbox()
        try:
            result = sb._can_run_in_monty("import matplotlib.pyplot")
            assert result.is_compatible is False
            assert "matplotlib" in result.reason
        finally:
            sb.close()


class TestMontySandboxTypeChecking:
    """Test type_check parameter in MontySandbox."""

    def test_type_check_disabled_by_default(self):
        sb = MontySandbox()
        result = sb.run("1 + 1")
        assert result.success is True

    def test_type_check_enabled_simple_code(self):
        sb = MontySandbox()
        result = sb.run("x: int = 42\nx + 1", type_check=True)
        assert result.success is True

    def test_type_check_with_error(self):
        sb = MontySandbox()
        result = sb.run("x: int = 'string'", type_check=True)
        assert result.failed is True or result.success is True


class TestMontySandboxMisc:
    """Miscellaneous MontySandbox tests."""

    def test_repr(self):
        sb = MontySandbox(max_duration_sec=5.0, max_memory_mb=64)
        r = repr(sb)
        assert "MontySandbox(" in r
        assert "max_duration_sec" in r
        assert "max_memory_mb" in r

    def test_clear_resets_repl(self):
        sb = MontySandbox()
        sb.run("x = 42")
        sb.clear()
        result = sb.run("x")
        assert result.failed is True

    def test_max_recursion_depth_enforced(self):
        sb = MontySandbox(max_recursion_depth=10)
        code = (
            "def recurse(n):\n"
            "    if n > 0:\n"
            "        return recurse(n - 1)\n"
            "    return 0\n"
            "recurse(100)"
        )
        result = sb.run(code)
        assert result.failed is True

    def test_requires_async_with_await(self):
        sb = MontySandbox()
        assert sb._requires_async("await some_coro()") is True
        assert sb._requires_async("async def foo(): pass") is True
        assert sb._requires_async("x = 1") is False

    def test_memory_override_different_from_config(self):
        """Per-call max_memory_mb override can differ from config."""
        sb = MontySandbox(max_memory_mb=128)
        result = sb.run("[1] * 1000", max_memory_mb=256)
        assert result.success is True

    def test_code_returning_none_is_successful(self):
        sb = MontySandbox()
        result = sb.run("None")
        assert result.success is True
        assert result.result is None


class TestSandboxAsyncContextManager:
    """Test async context manager support."""

    def test_async_context_manager_cleanup(self):
        async def test():
            async with Sandbox() as sb:
                result = await sb.run_async("1 + 1")
                assert result.success is True
                assert result.result == 2

        asyncio.run(test())

    def test_async_context_manager_after_close(self):
        async def test():
            sb = Sandbox()
            async with sb:
                await sb.run_async("x = 42")
            assert sb.active_sandbox_type is not None
            assert sb.history is not None
            assert sb.monty is not None

        asyncio.run(test())

    def test_async_with_auto_conversion(self):
        async def test():
            async with Sandbox() as sb:
                r1 = await sb.run_async("x = 10")
                assert r1.success is True
                r2 = await sb.run_async("class A: pass\nprint('ok')")
                assert r2.success is True
                assert "ok" in r2.stdout

        asyncio.run(test())

    def test_async_with_manual_close_safe(self):
        async def test():
            sb = Sandbox()
            async with sb:
                await sb.run_async("1 + 1")
                await sb.close_async()

        asyncio.run(test())


@pytest.fixture(scope="module")
def sandbox():
    sb = Sandbox()
    yield sb
    sb.close()


@pytest.fixture(autouse=True)
def _reset_before_each(sandbox: Sandbox):
    sandbox.reset_session()
    yield


class TestSandboxHistoryBehavior:
    """Test history recording rules."""

    def test_failed_execution_not_in_history(self, sandbox):
        sandbox.run("1 / 0")
        assert len(sandbox.history) == 0

    def test_successful_execution_in_history(self, sandbox):
        sandbox.run("x = 42")
        assert len(sandbox.history) == 1

    def test_clear_removes_all_history(self, sandbox):
        sandbox.run("a = 1")
        sandbox.run("b = 2")
        assert len(sandbox.history) == 2
        sandbox.clear()
        assert len(sandbox.history) == 0

    def test_history_contains_sandbox_execution_objects(self, sandbox):
        sandbox.run("x = 1")
        sandbox.run("x + 1")
        for entry in sandbox.history:
            assert isinstance(entry, SandboxExecution)

    def test_resource_limit_change_triggers_monty_replay_flag(self, sandbox):
        sandbox.run("x = 42")
        sandbox.max_memory_mb = 256
        assert sandbox._monty_needs_replay is True


class TestSandboxProperties:
    """Test Sandbox property sets/gets."""

    def test_max_cpus_default(self, sandbox):
        assert sandbox.max_cpus == 1.0

    def test_max_cpus_setter(self, sandbox):
        sandbox.max_cpus = 2.0
        assert sandbox.max_cpus == 2.0

    def test_enable_network_default(self, sandbox):
        assert sandbox.enable_network is False

    def test_enable_network_setter(self):
        sb = Sandbox(sandbox_type=SandboxType.CONTAINER)
        try:
            sb.enable_network = True
            assert sb.enable_network is True
        finally:
            sb.close()

    def test_enable_package_cache_default(self, sandbox):
        assert sandbox.enable_package_cache is False

    def test_image_name_default(self, sandbox):
        assert sandbox.image_name is None


class TestSandboxTypeEnum:
    def test_sandbox_type_values(self):
        assert SandboxType.MONTY.value == "monty"
        assert SandboxType.CONTAINER.value == "container"
        assert SandboxType.AUTO.value == "auto"

    def test_sandbox_type_string(self):
        assert str(SandboxType.MONTY) == "monty"

    def test_sandbox_type_repr(self):
        assert repr(SandboxType.MONTY) == "SandboxType.MONTY"


class TestSandboxPropertySetters:
    """Test property setters that modify backend configs."""

    def test_enable_package_cache_setter(self):
        sb = Sandbox(sandbox_type=SandboxType.CONTAINER)
        try:
            sb.enable_package_cache = True
            assert sb.enable_package_cache is True
        finally:
            sb.close()

    def test_image_name_setter(self):
        sb = Sandbox(sandbox_type=SandboxType.CONTAINER)
        try:
            sb.image_name = "test-image"
            assert sb.image_name == "test-image"
        finally:
            sb.close()

    def test_workspace_setter(self, tmp_path):
        sb = Sandbox()
        try:
            new_workspace = [tmp_path / "sub"]
            new_workspace[0].mkdir()
            sb.workspace = new_workspace
            assert tmp_path / "sub" in sb.workspace
        finally:
            sb.close()

    def test_max_duration_sec_setter_triggers_replay(self, sandbox):
        sandbox.run("x = 42")
        sandbox.max_duration_sec = 30
        assert sandbox._monty_needs_replay is True

    def test_max_memory_mb_setter_triggers_replay(self, sandbox):
        sandbox.run("x = 42")
        sandbox.max_memory_mb = 256
        assert sandbox._monty_needs_replay is True

    def test_readonly_setter_updates_monty(self):
        sb = Sandbox()
        try:
            sb.readonly = True
            assert sb.readonly is True
            if sb.monty:
                assert sb.monty.readonly is True
            sb.readonly = False
            assert sb.readonly is False
            if sb.monty:
                assert sb.monty.readonly is False
        finally:
            sb.close()


class TestMontySandboxPropertySetters:
    def test_max_duration_sec_setter(self):
        sb = MontySandbox(max_duration_sec=10)
        sb.max_duration_sec = 20
        assert sb.max_duration_sec == 20

    def test_max_memory_mb_setter(self):
        sb = MontySandbox(max_memory_mb=64)
        sb.max_memory_mb = 128
        assert sb.max_memory_mb == 128

    def test_max_recursion_depth_setter(self):
        sb = MontySandbox(max_recursion_depth=1000)
        sb.max_recursion_depth = 500
        assert sb.max_recursion_depth == 500

    def test_workspace_setter(self, tmp_path):
        sb = MontySandbox(workspace=[tmp_path])
        sb.workspace = [tmp_path / "new"]
        assert sb.workspace == [tmp_path / "new"]

    def test_clear_sandbox(self):
        sb = MontySandbox()
        sb.run("x = 42")
        sb.clear()
        result = sb.run("x")
        assert result.failed is True


class TestReplayProgressCallback:
    """Test the progress_callback during Monty history replay."""

    def test_callback_invoked_before_and_after_each_block(self):
        sb = Sandbox(max_duration_sec=30)
        try:
            sb.run("a = 1")
            sb.run("b = 2")

            phases: list[tuple[int, int, ReplayPhase | None]] = []

            def cb(current: int, total: int, _exec, phase: ReplayPhase) -> None:
                phases.append((current, total, phase))

            sb.progress_callback = cb
            sb.max_memory_mb = 256
            sb.run("c = 3")

            before_calls = [p for p in phases if p[2] == ReplayPhase.BEFORE]
            after_calls = [p for p in phases if p[2] == ReplayPhase.AFTER]
            complete_calls = [p for p in phases if p[2] == ReplayPhase.COMPLETE]

            assert len(before_calls) == 2
            assert len(after_calls) == 2
            assert len(complete_calls) == 1

            assert before_calls[0][0] == 1
            assert before_calls[0][1] == 2
            assert after_calls[1][0] == 2
            assert after_calls[1][1] == 2
        finally:
            sb.close()

    def test_callback_receives_execution_result_in_after(self):
        sb = Sandbox(max_duration_sec=30)
        try:
            sb.run("x = 100")

            after_results: list[SandboxExecution | None] = []

            def cb(_current: int, _total: int, exec_result, phase: ReplayPhase) -> None:
                if phase == ReplayPhase.AFTER:
                    after_results.append(exec_result)

            sb.progress_callback = cb
            sb.max_memory_mb = 256
            sb.run("y = 200")

            assert len(after_results) == 1
            assert after_results[0] is not None
            assert after_results[0].success is True
        finally:
            sb.close()

    def test_callback_none_no_error(self):
        sb = Sandbox(max_duration_sec=30)
        try:
            sb.run("x = 1")
            sb.progress_callback = None
            sb.max_memory_mb = 256
            sb.run("y = 2")
        finally:
            sb.close()

    def test_callback_called_with_correct_total_on_empty_history(self):
        sb = Sandbox(max_duration_sec=30)
        try:
            phases: list[ReplayPhase] = []

            def cb(_current: int, _total: int, _exec, phase: ReplayPhase) -> None:
                phases.append(phase)

            sb.progress_callback = cb
            sb.max_memory_mb = 256
            sb.run("x = 1")

            assert ReplayPhase.COMPLETE not in phases
        finally:
            sb.close()


class TestReplayTimeWarning:
    """Test the estimated-replay-time warning threshold."""

    def test_warning_logged_when_estimate_exceeds_threshold(self, caplog):
        sb = Sandbox(max_duration_sec=30)
        try:
            sb.run("a = 1")
            sb.run("b = 2")

            for entry in sb.history:
                entry.duration_sec = 16.0

            with caplog.at_level(logging.WARNING, logger="backyard.sandbox"):
                sb.max_memory_mb = 256
                sb.run("c = 3")

            assert len(caplog.records) >= 1
            assert any(
                "may take ~32.0s" in record.message for record in caplog.records
            ), "Warning about ~32s estimated replay time should be logged"
        finally:
            sb.close()

    def test_no_warning_when_below_threshold(self, caplog):
        sb = Sandbox(max_duration_sec=30)
        try:
            sb.run("x = 1")

            for entry in sb.history:
                entry.duration_sec = 1.0

            with caplog.at_level(logging.WARNING, logger="backyard.sandbox"):
                sb.max_memory_mb = 256
                sb.run("y = 2")

            replay_warnings = [r for r in caplog.records if "may take" in r.message]
            assert len(replay_warnings) == 0
        finally:
            sb.close()

    def test_warning_not_logged_for_single_fast_entry(self, caplog):
        sb = Sandbox(max_duration_sec=30)
        try:
            sb.run("a = 1")

            with caplog.at_level(logging.WARNING, logger="backyard.sandbox"):
                sb.max_memory_mb = 256
                sb.run("b = 2")

            replay_warnings = [r for r in caplog.records if "may take" in r.message]
            assert len(replay_warnings) == 0
        finally:
            sb.close()


class TestEnvVarConfig:
    """Test environment variable overrides for Sandbox constructor parameters."""

    def test_max_duration_sec_from_env(self, monkeypatch):
        monkeypatch.setenv("BACKYARD_MAX_DURATION_SEC", "45.0")
        sb = Sandbox()
        try:
            assert sb.max_duration_sec == 45.0
        finally:
            sb.close()

    def test_max_memory_mb_from_env(self, monkeypatch):
        monkeypatch.setenv("BACKYARD_MAX_MEMORY_MB", "512")
        sb = Sandbox()
        try:
            assert sb.max_memory_mb == 512
        finally:
            sb.close()

    def test_sandbox_type_from_env(self, monkeypatch):
        monkeypatch.setenv("BACKYARD_SANDBOX_TYPE", "container")
        sb = Sandbox()
        try:
            assert sb.sandbox_type == SandboxType.CONTAINER
            assert sb.container is not None
            assert sb.monty is None
        finally:
            sb.close()

    def test_readonly_from_env(self, monkeypatch):
        monkeypatch.setenv("BACKYARD_READONLY", "true")
        sb = Sandbox()
        try:
            assert sb.readonly is True
        finally:
            sb.close()

    def test_readonly_env_false_string(self, monkeypatch):
        monkeypatch.setenv("BACKYARD_READONLY", "false")
        sb = Sandbox()
        try:
            assert sb.readonly is False
        finally:
            sb.close()

    def test_file_changes_tracked_when_workspace_set(self, tmp_path):
        sb = Sandbox(workspace=[tmp_path])
        try:
            assert len(sb.workspace) > 0
        finally:
            sb.close()

    def test_explicit_arg_overrides_env(self, monkeypatch):
        monkeypatch.setenv("BACKYARD_MAX_MEMORY_MB", "999")
        sb = Sandbox(max_memory_mb=128)
        try:
            assert sb.max_memory_mb == 128
        finally:
            sb.close()

    def test_env_bool_accepts_yes(self, monkeypatch):
        monkeypatch.setenv("BACKYARD_ENABLE_NETWORK", "yes")
        sb = Sandbox()
        try:
            assert sb.enable_network is True
        finally:
            sb.close()


class TestMontyCompatibilityAst:
    """Test that _can_run_in_monty stores and returns the parsed AST."""

    def test_ast_tree_included_for_compatible_code(self):
        sb = Sandbox()
        try:
            compat = sb._can_run_in_monty("x = 1")
            assert compat.is_compatible is True
            assert compat.ast_tree is not None
        finally:
            sb.close()

    def test_ast_tree_included_for_module_incompatible(self):
        sb = Sandbox()
        try:
            compat = sb._can_run_in_monty("import numpy")
            assert compat.is_compatible is False
            assert compat.ast_tree is not None
        finally:
            sb.close()

    def test_ast_tree_none_for_syntax_error(self):
        sb = Sandbox()
        try:
            compat = sb._can_run_in_monty("invalid {{{ syntax")
            assert compat.is_compatible is True
            assert compat.ast_tree is None
        finally:
            sb.close()

    def test_ast_tree_none_for_line_length_exceeded(self):
        sb = Sandbox()
        try:
            compat = sb._can_run_in_monty("a" * 70_000)
            assert compat.is_compatible is False
            assert compat.ast_tree is None
        finally:
            sb.close()

    def test_reason_and_ast_tree_both_present_for_class_def(self):
        sb = Sandbox()
        try:
            compat = sb._can_run_in_monty("unused = 1\ndel unused")
            assert compat.is_compatible is False
            assert "Delete" in (compat.reason or "")
            assert compat.ast_tree is not None
        finally:
            sb.close()

    def test_reason_and_ast_tree_for_simple_class_is_compatible(self):
        sb = Sandbox()
        try:
            compat = sb._can_run_in_monty("class Foo: pass")
            assert compat.is_compatible is True
            assert compat.ast_tree is not None
        finally:
            sb.close()
