"""Unit tests for the Sandbox class (unified interface)."""

import textwrap
import pytest

from backyard import Sandbox, SandboxExecution, SandboxType, SandboxNotSupportedError


@pytest.fixture(scope="module")
def sandbox():
    sb = Sandbox()
    yield sb
    sb.close()


@pytest.fixture(autouse=True)
def _reset_before_each(sandbox: Sandbox):
    sandbox.reset_session()
    yield


class TestSandbox:
    """Test cases for the unified Sandbox class with fallback logic."""

    def test_sandbox_monty_auto(self, sandbox):
        """Test that simple code runs in Monty by default."""
        code = "print('Hello from Monty')\n1 + 2"
        result = sandbox.run(code)

        assert isinstance(result, SandboxExecution)
        assert sandbox.active_sandbox_type == SandboxType.MONTY
        assert "Hello from Monty" in result.stdout
        assert result.success is True

    def test_sandbox_stateful_execution(self, sandbox):
        """Test state preservation between sequential runs."""
        res1 = sandbox.run("x = 42")
        assert res1.success is True
        assert sandbox.active_sandbox_type == SandboxType.MONTY

        res2 = sandbox.run("print(x + 8)")
        assert res2.success is True
        assert "50" in res2.stdout

    def test_sandbox_multi_turn_variables(self, sandbox):
        """Test that variables persist across multiple executions."""
        sandbox.run("x = 10")
        sandbox.run("y = 20")
        res = sandbox.run("x + y")
        assert res.success is True
        assert res.result == 30

    def test_sandbox_fallback_to_container_classes(self):
        """Test fallback to container when class code also uses a `del` statement."""
        sandbox = Sandbox()
        try:
            # Class inheritance is supported in Monty 1.7, so use a `del`
            # statement to force a container fallback.
            code = textwrap.dedent("""
                class Base:
                    def greet(self):
                        return "base"

                class MyClass(Base):
                    def greet(self):
                        return "Hello from the container sandbox!"

                obj = MyClass()
                unused = 1
                del unused
                print(obj.greet())
            """)
            result = sandbox.run(code)

            assert isinstance(result, SandboxExecution)
            assert sandbox.active_sandbox_type == SandboxType.CONTAINER
            assert "Hello from the container sandbox!" in result.stdout
            assert result.success is True
        finally:
            sandbox.close()

    def test_sandbox_fallback_to_container_dependencies(self):
        """Test fallback to container-backed sandbox for external dependencies."""
        sandbox = Sandbox(enable_network=True)
        try:
            code = textwrap.dedent("""
                import json
                import datetime
                print("json and datetime are fine")
            """)
            sandbox.run(code)
            assert sandbox.active_sandbox_type == SandboxType.MONTY

            code_with_dep = textwrap.dedent("""
                import numpy
                print("numpy imported")
            """)
            sandbox.run(code_with_dep)
            assert sandbox.active_sandbox_type == SandboxType.CONTAINER
        finally:
            sandbox.close()

    def test_sandbox_stateful_auto_conversion(self):
        """Test that auto mode converts to container and replays history to restore state."""
        sandbox = Sandbox()
        try:
            sandbox.run("y = 100")
            assert sandbox.active_sandbox_type == SandboxType.MONTY

            # Class inheritance now stays in Monty; use a `del` statement to
            # trigger container conversion.
            res2 = sandbox.run("unused = 1\ndel unused\nprint(y + 20)")
            assert sandbox.active_sandbox_type == SandboxType.CONTAINER
            assert "120" in res2.stdout
        finally:
            sandbox.close()

    def test_failed_cell_mutations_replay_to_container(self):
        """A cell that raised after assigning still replays its partial state."""
        sandbox = Sandbox()
        try:
            sandbox.run("y = 100")
            failed = sandbox.run("z = y + 1\n1 / 0")
            assert failed.failed is True
            # The assignment before the error persists in the Monty session.
            assert sandbox.run("z").result == 101

            res = sandbox.run("unused = 1\ndel unused\nprint(z)")
            assert sandbox.active_sandbox_type == SandboxType.CONTAINER
            assert "101" in res.stdout
        finally:
            sandbox.close()

    def test_auto_conversion_blocked_after_external_functions(self):
        """Replay would re-invoke host functions, so auto-conversion is refused."""
        calls: list[int] = []

        def helper(x: int) -> int:
            calls.append(x)
            return x

        sandbox = Sandbox()
        try:
            sandbox.run("helper(1)", external_functions={"helper": helper})
            with pytest.raises(SandboxNotSupportedError):
                sandbox.run("unused = 1\ndel unused")
            assert sandbox.active_sandbox_type == SandboxType.MONTY
        finally:
            sandbox.close()

    def test_auto_conversion_blocked_after_wrapped_input(self):
        """A wrapper nested inside a dataclass field also blocks conversion."""
        from dataclasses import dataclass, is_dataclass

        from backyard import ClassInstance

        class RecursiveWrapper(ClassInstance):
            """Wrap nested dataclass fields recursively."""

            def convert_value(self, name, value):
                """Wrap nested dataclass instances, leaving plain data untouched."""
                if is_dataclass(value) and not isinstance(value, type):
                    return RecursiveWrapper(value, eager_attrs="all")
                return value

        @dataclass
        class Holder:
            point: object = None

        @dataclass
        class Point:
            x: int = 1

        sandbox = Sandbox()
        try:
            sandbox.run(
                "h.point.x",
                h=RecursiveWrapper(Holder(point=Point()), eager_attrs="all"),
            )
            with pytest.raises(SandboxNotSupportedError):
                sandbox.run("unused = 1\ndel unused")
            assert sandbox.active_sandbox_type == SandboxType.MONTY
        finally:
            sandbox.close()

    def test_sandbox_type_container_constructor(self):
        """Test that sandbox_type='container' starts in container immediately."""
        sandbox = Sandbox(sandbox_type=SandboxType.CONTAINER)
        try:
            assert sandbox.active_sandbox_type == SandboxType.CONTAINER
            assert sandbox.monty is None
            result = sandbox.run("1 + 1")
            assert result.success is True
            assert result.result == 2
        finally:
            sandbox.close()

    def test_resource_override_container(self):
        """Test per-call override of resource limits in run() (Container mode).

        Per-call max_duration_sec is not enforced in Monty mode — it is
        set at the pool level via request_timeout. The override still works
        in Container mode via asyncio.wait_for.
        """
        sandbox = Sandbox(sandbox_type=SandboxType.CONTAINER)
        try:
            code = "sum(range(50_000_000))"
            result = sandbox.run(code, max_duration_sec=0.1)
            assert result.timed_out is True
            assert result.exit_code == 124
        finally:
            sandbox.close()

    def test_sandbox_level_timeout(self):
        """Test sandbox-level max_duration_sec timeout in Monty mode."""
        sandbox = Sandbox(max_duration_sec=0.1)
        try:
            code = "sum(range(50_000_000))"
            result = sandbox.run(code)
            assert result.timed_out is True
            assert result.exit_code == 124
        finally:
            sandbox.close()

    def test_overflow_prevention(self, sandbox):
        """Test that the Sandbox prevents the 65536 column overflow in Monty by falling back to Container."""
        long_str = "a" * 70000
        code = f's = "{long_str}"\nprint(len(s))'

        result = sandbox.run(code)
        assert result.success is True
        assert result.stdout == "70000"
        assert sandbox.active_sandbox_type == SandboxType.CONTAINER

    def test_external_functions_container_fallback(self):
        """Test that external_functions work when code falls back to Container."""

        def my_helper(x: int) -> int:
            return x * 2

        # Use a `del` statement to force container fallback; classes stay in Monty.
        code = textwrap.dedent("""
            class Base: pass
            class Calculator(Base):
                def __init__(self):
                    self.value = 0

                def compute(self, x):
                    return my_helper(x)

            calc = Calculator()
            unused = 1
            del unused
            print(calc.compute(6))
        """)
        sandbox = Sandbox()
        try:
            result = sandbox.run(code, external_functions={"my_helper": my_helper})

            assert result.success is True
            assert "12" in result.stdout
            assert sandbox.active_sandbox_type == SandboxType.CONTAINER
        finally:
            sandbox.close()

    def test_external_functions_monty(self, sandbox):
        """Test that external_functions work in Monty when code is Monty-compatible."""

        def double(x: int) -> int:
            return x * 2

        code = "print(double(10))"
        result = sandbox.run(code, external_functions={"double": double})

        assert result.success is True
        assert "20" in result.stdout
        assert sandbox.active_sandbox_type == SandboxType.MONTY

    def test_file_change_tracking(self, tmp_path):
        """Test that file changes are tracked and reported in SandboxExecution."""
        sandbox = Sandbox(
            sandbox_type=SandboxType.CONTAINER,
            workspace=[tmp_path],
        )
        try:
            res = sandbox.run(
                "with open('test_file.txt', 'w') as f: f.write('hello')",
            )
            assert res.success is True
            assert res.file_changes is not None
            assert len(res.file_changes.added) == 1
            assert res.file_changes.added[0].name == "test_file.txt"
        finally:
            sandbox.close()

    def test_monty_mode_raises_error_for_incompatible_code(self):
        """Test that sandbox_type='monty' raises SandboxNotSupportedError for incompatible code."""
        sandbox = Sandbox(sandbox_type=SandboxType.MONTY)
        try:
            # Class inheritance works in Monty; use a `del` statement, which
            # still requires the container.
            code = "unused = 1\ndel unused"
            with pytest.raises(SandboxNotSupportedError):
                sandbox.run(code)
        finally:
            sandbox.close()

    def test_monty_mode_simple_class_succeeds(self):
        """Test that simple class definitions now succeed in Monty mode (v0.0.20)."""
        sandbox = Sandbox(sandbox_type=SandboxType.MONTY)
        try:
            result = sandbox.run("class Foo: pass\nFoo.x = 1\nFoo.x")
            assert result.success is True
            assert result.result == 1
        finally:
            sandbox.close()

    def test_monty_mode_compatible_code_ok(self, sandbox):
        """Test that Monty-compatible code works in monty mode."""
        sandbox2 = Sandbox(sandbox_type=SandboxType.MONTY)
        try:
            result = sandbox2.run("1 + 2")
            assert result.success is True
            assert result.result == 3
        finally:
            sandbox2.close()

    def test_clear_resets_state(self, sandbox):
        """Test that clear() resets history and active type."""
        sandbox.run("x = 42")
        assert len(sandbox.history) == 1
        assert sandbox.active_sandbox_type == SandboxType.MONTY

        sandbox.clear()
        assert len(sandbox.history) == 0
        assert sandbox.active_sandbox_type is None

        result = sandbox.run("x = 99")
        assert result.success is True

    def test_reset_session_preserves_container(self, sandbox):
        """Test that reset_session() clears state but keeps history/type manageable."""
        sandbox.run("x = 1")
        sandbox.run("y = 2")
        assert len(sandbox.history) == 2

        sandbox.reset_session()
        assert len(sandbox.history) == 0
        assert sandbox.active_sandbox_type is None

    def test_history_is_list_of_sandbox_execution(self, sandbox):
        """Test that history contains SandboxExecution objects."""
        sandbox.run("a = 1")
        sandbox.run("b = 2")
        sandbox.run("a + b")
        assert len(sandbox.history) == 3
        for entry in sandbox.history:
            assert isinstance(entry, SandboxExecution)

    def test_context_manager(self):
        """Test that Sandbox works as a context manager."""
        with Sandbox() as sb:
            result = sb.run("print('hello')")
            assert result.success is True

    def test_sandbox_repr(self, sandbox):
        """Test that __repr__ works without error."""
        r = repr(sandbox)
        assert "Sandbox(" in r
        assert "max_duration_sec" in r

    def test_run_async_monty(self, sandbox):
        """Test async execution with Monty-compatible code."""
        import asyncio

        async def run():
            res = await sandbox.run_async("print('async hello')\n42")
            return res

        result = asyncio.run(run())
        assert result.success is True
        assert "async hello" in result.stdout
        assert result.result == 42

    def test_run_async_auto_conversion(self):
        """Test async execution converts to container when needed."""
        import asyncio

        sandbox = Sandbox()
        try:

            async def run():
                res1 = await sandbox.run_async("print('monty execution')")
                # Classes and inheritance stay in Monty; use a `del`
                # statement to force conversion.
                res2 = await sandbox.run_async(
                    "unused = 1\ndel unused\nprint('container execution')"
                )
                return res1, res2

            r1, r2 = asyncio.run(run())
            assert r1.success is True
            assert r2.success is True
            assert "container execution" in r2.stdout
            assert sandbox.active_sandbox_type == SandboxType.CONTAINER
        finally:
            sandbox.close()

    def test_close_and_close_async(self, sandbox):
        """Test that close and close_async clean up state."""
        import asyncio

        sandbox.run("print('test')")
        assert sandbox.active_sandbox_type is not None
        sandbox.close()
        assert sandbox.container is None or sandbox.container.container_id is None
        assert sandbox.active_sandbox_type is not None

        sb = Sandbox()
        try:
            sb.run("print('test')")
            assert sb.active_sandbox_type is not None
            asyncio.run(sb.close_async())
            assert sb.container is None or sb.container.container_id is None
        finally:
            sb.close()

    def test_lazy_container_not_created_until_conversion(self):
        """Test that ContainerSandbox is not created until first auto-conversion."""
        sandbox = Sandbox()
        try:
            assert sandbox.container is None
            sandbox.run("print('monty')")
            assert sandbox.container is None
            assert sandbox.active_sandbox_type == SandboxType.MONTY
        finally:
            sandbox.close()

    def test_ping_in_monty_mode(self, sandbox):
        """Test that ping() returns True in Monty mode."""
        sandbox.run("x = 1")
        assert sandbox.active_sandbox_type == SandboxType.MONTY
        assert sandbox.ping() is True

    def test_ping_in_container_mode(self):
        """Test that ping() returns True after upgrading to container."""
        sandbox = Sandbox(enable_network=True)
        try:
            sandbox.run("import json; print('monty')")
            sandbox.run("unused = 1\ndel unused; print('container')")
            assert sandbox.active_sandbox_type == SandboxType.CONTAINER
            assert sandbox.ping() is True
        finally:
            sandbox.close()

    def test_update_resource_limits_sets_config(self, sandbox):
        """Test that update_resource_limits() updates config values."""
        sandbox.update_resource_limits(memory_mb=512, cpus=2.0)
        assert sandbox.max_memory_mb == 512
        assert sandbox.max_cpus == 2.0


def test_auto_conversion_blocked_after_recursive_wrapper():
    """A subclassed `ClassInstance` nested in a dataclass also blocks conversion."""
    from dataclasses import dataclass

    from backyard import ClassInstance, SandboxConversionError

    class RecursiveWrapper(ClassInstance):
        """Wrap nested dataclass fields recursively (the documented pattern)."""

        def convert_value(self, name, value):
            """Wrap nested dataclass instances, leaving plain data untouched."""
            from dataclasses import is_dataclass

            if is_dataclass(value) and not isinstance(value, type):
                return RecursiveWrapper(value, eager_attrs="all")
            return value

    @dataclass
    class Point:
        x: int = 1

    @dataclass
    class Line:
        a: object = None

    sandbox = Sandbox()
    try:
        wrapped = RecursiveWrapper(Line(a=Point()), eager_attrs="all")
        result = sandbox.run("l.a.x", l=wrapped)
        assert result.success is True
        assert result.result == 1
        with pytest.raises(SandboxNotSupportedError):
            sandbox.run("unused = 1\ndel unused")
        assert sandbox.active_sandbox_type == SandboxType.MONTY
        # An unwrapped nested dataclass fails feed conversion instead.
        failure = sandbox.run("l.a.x", l=Line(a=Point()))
        assert failure.failed is True
        assert isinstance(failure.errors[0], SandboxConversionError)
    finally:
        sandbox.close()


def test_explicit_convert_to_container_blocked_without_force():
    """`convert(CONTAINER)` refuses unsafe replay unless `force=True`."""
    sandbox = Sandbox()
    try:
        sandbox.run("x = 1", external_functions={"noop": lambda: 1})
        # The cell above ran without calling the function but was registered
        # with external_functions, so replay remains unsafe by policy.
        with pytest.raises(SandboxNotSupportedError):
            sandbox.convert(SandboxType.CONTAINER)
        sandbox.convert(SandboxType.CONTAINER, force=True)
        assert sandbox.active_sandbox_type == SandboxType.CONTAINER
    finally:
        sandbox.close()


def test_monty_stdout_truncated_at_cap():
    """One huge print chunk is truncated at the capture cap, not overshot."""
    import backyard.monty_sandbox as ms

    original = ms._MAX_CAPTURED_STDOUT_CHARS
    ms._MAX_CAPTURED_STDOUT_CHARS = 16
    try:
        sandbox = Sandbox()
        try:
            result = sandbox.run("print('x' * 1000)")
            assert result.success is True
            assert len(result.stdout) <= 16
        finally:
            sandbox.close()
    finally:
        ms._MAX_CAPTURED_STDOUT_CHARS = original
