"""Tests for Monty v0.0.20 new features.

Covers:
  - Class definitions (simple, with methods, inheritance rejection)
  - Class/function decorators
  - Native @dataclass (bare decorator, equality, repr)
  - collections (deque, Counter, defaultdict, namedtuple)
  - itertools (count, repeat, chain, islice, pairwise, compress, cycle)
  - os wrappers (listdir, stat, fspath) + pathlib / operator
"""

import textwrap


from backyard import MontySandbox


class TestClassDefinitions:
    """User-defined classes are now supported in Monty (v0.0.19+)."""

    def test_simple_class(self):
        sb = MontySandbox()
        try:
            result = sb.run(
                textwrap.dedent("""
                class Foo:
                    x = 1
                Foo.x
            """)
            )
            assert result.success is True
            assert result.result == 1
        finally:
            sb.close()

    def test_class_with_init_and_method(self):
        sb = MontySandbox()
        try:
            result = sb.run(
                textwrap.dedent("""
                class Foo:
                    def __init__(self, val):
                        self.val = val
                    def get(self):
                        return self.val * 2
                Foo(21).get()
            """)
            )
            assert result.success is True
            assert result.result == 42
        finally:
            sb.close()

    def test_class_state_persists_across_runs(self):
        sb = MontySandbox()
        try:
            sb.run(
                textwrap.dedent("""
                class Counter:
                    def __init__(self):
                        self.n = 0
                    def inc(self):
                        self.n += 1
                        return self.n
                c = Counter()
            """)
            )
            result = sb.run("c.inc()")
            assert result.success is True
            assert result.result == 1
            result = sb.run("c.inc()")
            assert result.result == 2
        finally:
            sb.close()

    def test_class_inheritance(self):
        sb = MontySandbox()
        try:
            result = sb.run(
                textwrap.dedent("""
                class Bar:
                    def value(self):
                        return 21

                class Foo(Bar):
                    def doubled(self):
                        return self.value() * 2

                Foo().doubled()
            """)
            )
            assert result.success is True
            assert result.result == 42
        finally:
            sb.close()

    def test_method_decorator_is_rejected(self):
        sb = MontySandbox()
        try:
            result = sb.run(
                textwrap.dedent("""
                class Foo:
                    @classmethod
                    def bar(cls): pass
            """)
            )
            assert result.failed is True
        finally:
            sb.close()


class TestDecorators:
    """Function decorators (v0.0.20 PR #590) and class decorators (v0.0.19)."""

    def test_function_decorator(self):
        sb = MontySandbox()
        try:
            result = sb.run(
                textwrap.dedent("""
                def deco(fn):
                    def wrapper(*args, **kwargs):
                        return fn(*args, **kwargs) * 2
                    return wrapper

                @deco
                def foo(x):
                    return x + 1

                foo(5)
            """)
            )
            assert result.success is True
            assert result.result == 12
        finally:
            sb.close()

    def test_stacked_function_decorators(self):
        sb = MontySandbox()
        try:
            result = sb.run(
                textwrap.dedent("""
                def add1(fn):
                    def w(*a, **k): return fn(*a, **k) + 1
                    return w
                def mul2(fn):
                    def w(*a, **k): return fn(*a, **k) * 2
                    return w
                @add1
                @mul2
                def foo(x): return x
                foo(5)
            """)
            )
            # mul2 first: 5*2=10, then add1: 10+1=11
            assert result.success is True
            assert result.result == 11
        finally:
            sb.close()

    def test_class_decorator(self):
        sb = MontySandbox()
        try:
            result = sb.run(
                textwrap.dedent("""
                def deco(cls):
                    cls.decorated = True
                    return cls

                @deco
                class Foo:
                    pass

                Foo.decorated
            """)
            )
            assert result.success is True
            assert result.result is True
        finally:
            sb.close()

    def test_decorator_with_arguments(self):
        sb = MontySandbox()
        try:
            result = sb.run(
                textwrap.dedent("""
                def repeat(n):
                    def deco(fn):
                        def w(*a, **k):
                            r = None
                            for _ in range(n):
                                r = fn(*a, **k)
                            return r
                        return w
                    return deco

                @repeat(3)
                def foo():
                    return 1

                foo()
            """)
            )
            assert result.success is True
            assert result.result == 1
        finally:
            sb.close()


class TestNativeDataclass:
    """Native @dataclass defined inside the sandbox (v0.0.20 PR #626)."""

    def test_bare_dataclass(self):
        sb = MontySandbox()
        try:
            result = sb.run(
                textwrap.dedent("""
                from dataclasses import dataclass, is_dataclass

                @dataclass
                class Point:
                    x: int
                    y: int

                p = Point(1, 2)
                (p.x, p.y, is_dataclass(Point), is_dataclass(p))
            """)
            )
            assert result.success is True
            assert result.result == (1, 2, True, True)
        finally:
            sb.close()

    def test_dataclass_equality_and_repr(self):
        sb = MontySandbox()
        try:
            result = sb.run(
                textwrap.dedent("""
                from dataclasses import dataclass
                @dataclass
                class Point:
                    x: int
                    y: int
                p1 = Point(1, 2)
                p2 = Point(1, 2)
                p3 = Point(2, 3)
                (p1 == p2, p1 == p3, repr(p1))
            """)
            )
            assert result.success is True
            assert result.result[0] is True
            assert result.result[1] is False
            assert "Point" in result.result[2]
        finally:
            sb.close()

    def test_dataclass_with_method(self):
        sb = MontySandbox()
        try:
            result = sb.run(
                textwrap.dedent("""
                from dataclasses import dataclass
                @dataclass
                class Point:
                    x: int
                    y: int
                    def sum(self): return self.x + self.y
                Point(3, 4).sum()
            """)
            )
            assert result.success is True
            assert result.result == 7
        finally:
            sb.close()

    def test_dataclass_is_unhashable_by_default(self):
        sb = MontySandbox()
        try:
            result = sb.run(
                textwrap.dedent("""
                from dataclasses import dataclass
                @dataclass
                class P:
                    x: int
                p = P(1)
                try:
                    hash(p)
                    ok = False
                except TypeError:
                    ok = True
                ok
            """)
            )
            assert result.success is True
            assert result.result is True
        finally:
            sb.close()


class TestCollections:
    """collections module added in v0.0.20 PR #608."""

    def test_deque_basic(self):
        sb = MontySandbox()
        try:
            result = sb.run(
                textwrap.dedent("""
                from collections import deque
                q = deque([1, 2, 3])
                q.append(4)
                q.appendleft(0)
                list(q)
            """)
            )
            assert result.success is True
            assert result.result == [0, 1, 2, 3, 4]
        finally:
            sb.close()

    def test_deque_maxlen(self):
        sb = MontySandbox()
        try:
            result = sb.run(
                textwrap.dedent("""
                from collections import deque
                q = deque([1, 2, 3], maxlen=2)
                q.append(4)
                list(q)
            """)
            )
            assert result.success is True
            assert result.result == [3, 4]
        finally:
            sb.close()

    def test_counter(self):
        sb = MontySandbox()
        try:
            result = sb.run(
                textwrap.dedent("""
                from collections import Counter
                c = Counter(['a', 'b', 'a', 'c', 'a'])
                (c['a'], c.most_common(1)[0][0], c.total())
            """)
            )
            assert result.success is True
            assert result.result == (3, "a", 5)
        finally:
            sb.close()

    def test_defaultdict(self):
        sb = MontySandbox()
        try:
            result = sb.run(
                textwrap.dedent("""
                from collections import defaultdict
                d = defaultdict(int)
                d['a'] += 1
                d['b'] += 5
                (d['a'], d['b'], d['missing'])
            """)
            )
            assert result.success is True
            assert result.result == (1, 5, 0)
        finally:
            sb.close()

    def test_namedtuple(self):
        sb = MontySandbox()
        try:
            result = sb.run(
                textwrap.dedent("""
                from collections import namedtuple
                Point = namedtuple('Point', ['x', 'y'])
                p = Point(3, 4)
                (p.x, p.y, p._fields, p._asdict()['x'])
            """)
            )
            assert result.success is True
            assert result.result[0] == 3
            assert result.result[1] == 4
            assert result.result[2] == ("x", "y")
            assert result.result[3] == 3
        finally:
            sb.close()

    def test_namedtuple_isinstance(self):
        sb = MontySandbox()
        try:
            result = sb.run(
                textwrap.dedent("""
                from collections import namedtuple
                Point = namedtuple('Point', ['x', 'y'])
                p = Point(1, 2)
                isinstance(p, tuple)
            """)
            )
            assert result.success is True
            assert result.result is True
        finally:
            sb.close()


class TestItertools:
    """itertools module added in v0.0.20 PRs #632, #635."""

    def test_count(self):
        sb = MontySandbox()
        try:
            result = sb.run(
                textwrap.dedent("""
                import itertools
                c = itertools.count(10, 2)
                [next(c), next(c), next(c)]
            """)
            )
            assert result.success is True
            assert result.result == [10, 12, 14]
        finally:
            sb.close()

    def test_repeat(self):
        sb = MontySandbox()
        try:
            result = sb.run(
                textwrap.dedent("""
                import itertools
                list(itertools.repeat(10, 3))
            """)
            )
            assert result.success is True
            assert result.result == [10, 10, 10]
        finally:
            sb.close()

    def test_chain(self):
        sb = MontySandbox()
        try:
            result = sb.run(
                textwrap.dedent("""
                import itertools
                list(itertools.chain([1, 2], [3, 4]))
            """)
            )
            assert result.success is True
            assert result.result == [1, 2, 3, 4]
        finally:
            sb.close()

    def test_islice(self):
        sb = MontySandbox()
        try:
            result = sb.run(
                textwrap.dedent("""
                import itertools
                list(itertools.islice([1, 2, 3, 4, 5], 3))
            """)
            )
            assert result.success is True
            assert result.result == [1, 2, 3]
        finally:
            sb.close()

    def test_islice_with_step(self):
        sb = MontySandbox()
        try:
            result = sb.run(
                textwrap.dedent("""
                import itertools
                list(itertools.islice(range(10), 2, 8, 2))
            """)
            )
            assert result.success is True
            assert result.result == [2, 4, 6]
        finally:
            sb.close()

    def test_pairwise(self):
        sb = MontySandbox()
        try:
            result = sb.run(
                textwrap.dedent("""
                import itertools
                list(itertools.pairwise([1, 2, 3, 4]))
            """)
            )
            assert result.success is True
            assert result.result == [(1, 2), (2, 3), (3, 4)]
        finally:
            sb.close()

    def test_compress(self):
        sb = MontySandbox()
        try:
            result = sb.run(
                textwrap.dedent("""
                import itertools
                list(itertools.compress('ABCDEF', [1, 0, 1, 0, 1, 1]))
            """)
            )
            assert result.success is True
            assert result.result == ["A", "C", "E", "F"]
        finally:
            sb.close()

    def test_cycle(self):
        sb = MontySandbox()
        try:
            result = sb.run(
                textwrap.dedent("""
                import itertools
                list(itertools.islice(itertools.cycle([1, 2]), 4))
            """)
            )
            assert result.success is True
            assert result.result == [1, 2, 1, 2]
        finally:
            sb.close()


class TestOsAndPathlib:
    """os and pathlib expansions in v0.0.20 PR #622, #621."""

    def test_path_div_path(self):
        sb = MontySandbox()
        try:
            result = sb.run(
                textwrap.dedent("""
                from pathlib import Path
                str(Path('/a') / Path('b'))
            """)
            )
            assert result.success is True
            assert result.result == "/a/b"
        finally:
            sb.close()

    def test_str_div_path(self):
        sb = MontySandbox()
        try:
            result = sb.run(
                textwrap.dedent("""
                from pathlib import Path
                str('a' / Path('b'))
            """)
            )
            assert result.success is True
            assert result.result == "a/b"
        finally:
            sb.close()

    def test_os_listdir(self, tmp_path):
        ws = tmp_path / "ws"
        ws.mkdir()
        (ws / "a.txt").write_text("hi")
        (ws / "b.txt").write_text("hi2")
        sb = MontySandbox(workspace=[ws])
        try:
            result = sb.run(
                textwrap.dedent("""
                import os
                sorted(os.listdir('/sandbox/ws'))
            """)
            )
            assert result.success is True
            assert result.result == ["a.txt", "b.txt"]
        finally:
            sb.close()

    def test_os_constants(self):
        sb = MontySandbox()
        try:
            result = sb.run(
                textwrap.dedent("""
                import os
                (os.sep, os.curdir, os.pardir, os.name)
            """)
            )
            assert result.success is True
            assert result.result[0] == "/"
            assert result.result[1] == "."
            assert result.result[2] == ".."
        finally:
            sb.close()

    def test_os_fspath(self):
        sb = MontySandbox()
        try:
            result = sb.run(
                textwrap.dedent("""
                import os
                from pathlib import Path
                os.fspath(Path('/a/b'))
            """)
            )
            assert result.success is True
            assert result.result == "/a/b"
        finally:
            sb.close()
