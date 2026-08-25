"""Unified Sandbox tests for v0.0.20 Monty features staying in Monty."""

import textwrap

from backyard import Sandbox, SandboxType


class TestUnifiedSandboxStaysInMonty:
    """New stdlib/features should not trigger transparent conversion."""

    def test_simple_class_stays_in_monty(self):
        sb = Sandbox(sandbox_type="auto")
        try:
            result = sb.run(
                textwrap.dedent("""
                class Foo:
                    def __init__(self, x):
                        self.x = x
                    def get(self):
                        return self.x * 2
                Foo(10).get()
            """)
            )
            assert result.success is True
            assert result.result == 20
            assert sb.active_sandbox_type == SandboxType.MONTY
        finally:
            sb.close()

    def test_dataclass_stays_in_monty(self):
        sb = Sandbox(sandbox_type="auto")
        try:
            result = sb.run(
                textwrap.dedent("""
                from dataclasses import dataclass
                @dataclass
                class Point:
                    x: int
                    y: int
                Point(3, 4).y
            """)
            )
            assert result.success is True
            assert result.result == 4
            assert sb.active_sandbox_type == SandboxType.MONTY
        finally:
            sb.close()

    def test_function_decorator_stays_in_monty(self):
        sb = Sandbox(sandbox_type="auto")
        try:
            result = sb.run(
                textwrap.dedent("""
                def deco(fn):
                    def w(*a, **k): return fn(*a, **k) + 1
                    return w
                @deco
                def foo(x): return x
                foo(5)
            """)
            )
            assert result.success is True
            assert result.result == 6
            assert sb.active_sandbox_type == SandboxType.MONTY
        finally:
            sb.close()

    def test_collections_stays_in_monty(self):
        sb = Sandbox(sandbox_type="auto")
        try:
            result = sb.run(
                textwrap.dedent("""
                from collections import deque, Counter, defaultdict, namedtuple
                q = deque([1, 2])
                c = Counter(['a', 'a', 'b'])
                d = defaultdict(int)
                d['x'] += 1
                NT = namedtuple('NT', ['a', 'b'])
                (list(q), c['a'], d['x'], NT(1, 2).a)
            """)
            )
            assert result.success is True
            assert sb.active_sandbox_type == SandboxType.MONTY
            assert result.result == ([1, 2], 2, 1, 1)
        finally:
            sb.close()

    def test_itertools_stays_in_monty(self):
        sb = Sandbox(sandbox_type="auto")
        try:
            result = sb.run(
                textwrap.dedent("""
                import itertools
                a = list(itertools.islice([1, 2, 3, 4], 2))
                b = list(itertools.chain([1], [2, 3]))
                c = list(itertools.pairwise([1, 2, 3]))
                d = list(itertools.compress('ABC', [1, 0, 1]))
                e = list(itertools.islice(itertools.cycle([1, 2]), 3))
                (a, b, c, d, e)
            """)
            )
            assert result.success is True
            assert sb.active_sandbox_type == SandboxType.MONTY
            assert result.result == (
                [1, 2],
                [1, 2, 3],
                [(1, 2), (2, 3)],
                ["A", "C"],
                [1, 2, 1],
            )
        finally:
            sb.close()

    def test_os_and_pathlib_stays_in_monty(self):
        sb = Sandbox(sandbox_type="auto")
        try:
            result = sb.run(
                textwrap.dedent("""
                from pathlib import Path
                import os
                (str(Path('/a') / Path('b')), str('x' / Path('y')), os.sep)
            """)
            )
            assert result.success is True
            assert sb.active_sandbox_type == SandboxType.MONTY
            assert result.result == ("/a/b", "x/y", "/")
        finally:
            sb.close()

    def test_collections_and_itertools_imports_compatible(self):
        sb = Sandbox()
        try:
            assert (
                sb._can_run_in_monty("from collections import deque").is_compatible
                is True
            )
            assert sb._can_run_in_monty("import collections").is_compatible is True
            assert sb._can_run_in_monty("import itertools").is_compatible is True
            assert (
                sb._can_run_in_monty("from itertools import islice").is_compatible
                is True
            )
        finally:
            sb.close()

    def test_inheritance_still_routes_to_container(self):
        sb = Sandbox()
        try:
            compat = sb._can_run_in_monty("class Foo(Bar): pass")
            assert compat.is_compatible is False
            assert "Class inheritance" in compat.reason
            target, _ = sb._resolve_target_type("class Foo(Bar): pass")
            assert target == SandboxType.CONTAINER
        finally:
            sb.close()

    def test_method_decorator_still_routes_to_container(self):
        sb = Sandbox()
        try:
            compat = sb._can_run_in_monty(
                "class Foo:\n    @classmethod\n    def bar(cls): pass"
            )
            assert compat.is_compatible is False
            assert "Method decorator" in compat.reason
        finally:
            sb.close()
