from __future__ import annotations

import textwrap

from codepicture.denylist import build_denylist
from codepicture.models import Edge, EdgeKind, Graph, SymbolKind
from codepicture.parser import detect_src_roots, module_name, parse_module
from codepicture.resolver import build_graph

DENY = build_denylist()


def graph_of(files: dict[str, str], **options: tuple[str, ...]) -> Graph:
    return build_graph(
        {path: textwrap.dedent(text).lstrip("\n").encode() for path, text in files.items()},
        exclude=options.get("exclude", ()),
        src_roots=options.get("src_roots", ()),
        denylist=build_denylist(options.get("denylist_extra", ())),
    )


def edges(graph: Graph) -> set[tuple[str, str, str]]:
    return {(e.source, e.target, e.kind.value) for e in graph.edges}


def reasons(graph: Graph) -> dict[str, str]:
    return {item.call.text: item.reason for item in graph.unresolved}


def test_module_names() -> None:
    assert module_name("src/pkg/mod.py", ("src",)) == ("pkg.mod", False)
    assert module_name("src/pkg/__init__.py", ("src",)) == ("pkg", True)
    assert module_name("tools/run.py", ("src",)) == ("tools.run", False)
    assert module_name("__init__.py", ()) == ("__init__", True)
    assert detect_src_roots(["src/a.py"], ()) == ("src",)
    assert detect_src_roots(["a.py"], ()) == ()
    assert detect_src_roots(["src/a.py"], ("lib",)) == ("lib",)


def test_parse_failure_returns_none() -> None:
    assert parse_module(b"def broken(:\n", "x.py", "x", False) is None
    assert parse_module(b"x = '\0'\0", "x.py", "x", False) is None


def test_symbols_spans_and_line_owners() -> None:
    source = textwrap.dedent(
        '''
        """Doc."""
        import os

        @decorator
        def top(a, *args, kw=1, **rest):
            def inner():
                return lambda: 1
            return inner()


        class Box(Base):
            size = compute()

            @staticmethod
            def make(x):
                return x

            class Inner:
                def deep(self):
                    return 1

        if __name__ == "__main__":
            top(1)
        '''
    ).lstrip("\n")
    info = parse_module(source.encode(), "m.py", "m", False)
    assert info is not None
    top = info.symbols["m.top"]
    assert (top.start_line, top.end_line) == (4, 8)
    assert info.owner_of(4) == "m.top"  # decorator line
    assert info.owner_of(7) == "m.top"  # nested lambda folds into top
    assert info.owner_of(9) == ""  # blank line between defs
    assert info.owner_of(12) == "m.Box"  # class body outside methods
    assert info.owner_of(16) == "m.Box.make"
    assert info.owner_of(20) == "m.Box.Inner.deep"
    assert info.owner_of(23) == "m.<module>"
    assert info.owner_of(1) == "m.<module>"
    assert info.owner_of(999) == ""
    assert info.symbols["m.Box.make"].kind is SymbolKind.METHOD
    assert info.symbols["m.Box.Inner"].kind is SymbolKind.CLASS
    assert info.symbols["m.<module>"].label == "module-level code"
    assert info.symbols["m.Box"].label == "Box"
    assert info.symbols["m.top"].label == "top()"
    assert "m.Box.make" not in info.first_params
    assert info.first_params["m.Box.Inner.deep"] == "self"
    assert info.local_names["m.top"] >= {"a", "args", "kw", "rest"}
    assert info.local_defs["m.top"] == {"inner"}
    assert info.class_bases["m.Box"] == ["Base"]


def test_module_without_module_level_code_has_no_module_node() -> None:
    info = parse_module(b"def f():\n    return 1\n", "m.py", "m", False)
    assert info is not None
    assert "m.<module>" not in info.symbols


def test_direct_imported_aliased_and_relative_calls() -> None:
    graph = graph_of(
        {
            "pkg/__init__.py": "from .impl import exported\n",
            "pkg/impl.py": """
                def exported():
                    return helper()

                def helper():
                    return 1
                """,
            "pkg/sub/__init__.py": "",
            "pkg/sub/use.py": """
                import pkg.impl
                import pkg.impl as impl_alias
                from .. import exported
                from ..impl import helper as h
                from pkg import impl

                def run():
                    exported()
                    h()
                    impl.helper()
                    impl_alias.helper()
                    pkg.impl.helper()
                """,
        }
    )
    assert edges(graph) >= {
        ("pkg.impl.exported", "pkg.impl.helper", "solid"),
        ("pkg.sub.use.run", "pkg.impl.exported", "solid"),
        ("pkg.sub.use.run", "pkg.impl.helper", "solid"),
    }
    assert graph.unresolved == []
    assert ("pkg.sub.use", "pkg.impl") in graph.module_imports
    assert ("pkg", "pkg.impl") in graph.module_imports


def test_star_imports() -> None:
    graph = graph_of(
        {
            "a.py": "def tool():\n    return 1\n",
            "b.py": "from a import *\n\ndef run():\n    return tool()\n",
            "c.py": "from os.path import *\n\ndef run():\n    return join('a')\n",
            "d.py": "from b import *\n\ndef run():\n    return tool()\n",
        }
    )
    assert ("b.run", "a.tool", "solid") in edges(graph)
    assert ("d.run", "a.tool", "solid") in edges(graph)
    assert graph.unresolved == []
    assert ("b", "a") in graph.module_imports


def test_classes_init_self_cls_super_and_inheritance() -> None:
    graph = graph_of(
        {
            "base.py": """
                class Base:
                    def __init__(self):
                        self.setup()

                    def setup(self):
                        return 1

                    def hook(self):
                        return 0
                """,
            "child.py": """
                from base import Base
                import base


                class Plain:
                    pass


                class Child(base.Base):
                    def __init__(self):
                        super().__init__()
                        self.hook()

                    @classmethod
                    def build(cls):
                        return cls.create()

                    @classmethod
                    def create(cls):
                        return cls()

                    def hook(self):
                        return super().hook()


                def make():
                    Plain()
                    Child.build()
                    return Child()
                """,
        }
    )
    found = edges(graph)
    assert ("base.Base.__init__", "base.Base.setup", "solid") in found
    assert ("child.Child.__init__", "base.Base.__init__", "solid") in found
    assert ("child.Child.__init__", "child.Child.hook", "solid") in found
    assert ("child.Child.build", "child.Child.create", "solid") in found
    assert ("child.Child.hook", "base.Base.hook", "solid") in found
    assert ("child.make", "child.Plain", "solid") in found
    assert ("child.make", "child.Child.build", "solid") in found
    assert ("child.make", "child.Child.__init__", "solid") in found
    assert ("child.Child.create", "child.Child.__init__", "solid") in found
    assert graph.unresolved == []


def test_external_bases_and_super_edge_cases() -> None:
    graph = graph_of(
        {
            "t.py": """
                import unittest
                from typing import Generic, TypeVar

                T = TypeVar("T")


                class Case(unittest.TestCase):
                    def test_x(self):
                        self.assertEqual(1, 1)
                        super().setUp()


                class Box(Generic[T]):
                    def get_item(self):
                        return super().missing()


                class Root(object):
                    def __init__(self):
                        super().__init__()
                        super().other()
                        self.absent()


                class A(B):
                    def ping(self):
                        return self.pong()


                class B(A):
                    pass


                def loose():
                    return super().thing()
                """,
        }
    )
    why = reasons(graph)
    assert "self.assertEqual" not in why
    assert why["super().other"] == "super().other() not found"
    assert why["super().thing"] == "super() outside a method"
    assert "super().missing" not in why  # Generic base is outside the repo
    assert "self.absent" not in why  # no repo method by that name
    assert "self.pong" not in why


def test_likely_ambiguous_denylisted_and_external_method_calls() -> None:
    graph = graph_of(
        {
            "store.py": """
                class Store:
                    def persist(self, row):
                        return row

                    def get(self, key):
                        return key

                    def handle(self):
                        return 1


                class Other:
                    def handle(self):
                        return 2
                """,
            "use.py": """
                import json

                cache = {}


                def run(repo, items):
                    repo.persist(1)
                    repo.get("k")
                    repo.handle()
                    repo.flush_all()
                    items.append(1)
                    cache.update({})
                    cache.persist(2)
                    load().persist(3)
                    "".join(items)
                    str(items).strip()
                    [1].count(1)
                    json.loads("{}")
                    len(items)
                    run.cache_clear()
                    repo.__enter__()
                    undefined_name.persist()
                    undefined_name()
                    repo()
                    items[0]()
                    return getattr(repo, "x")()
                """,
        },
    )
    found = edges(graph)
    assert ("use.run", "store.Store.persist", "likely") in found
    why = reasons(graph)
    assert why["repo.get"] == "common method name .get()"
    assert why["repo.handle"] == "2 repo methods named handle"
    assert why["undefined_name"] == "cannot resolve undefined_name"
    assert why["repo"] == "local callable repo"
    assert why["items[0]"] == "dynamic call items[0]"
    assert why["getattr(repo, 'x')"] == "dynamic call getattr(repo, 'x')"
    assert "repo.flush_all" not in why
    assert "items.append" not in why
    assert "json.loads" not in why
    assert "repo.__enter__" not in why
    assert "run.cache_clear" not in why
    assert why["load"] == "cannot resolve load"
    assert len(graph.unresolved) == 7


def test_denylist_extra_blocks_name_matching() -> None:
    files = {
        "a.py": "class A:\n    def process(self):\n        return 1\n",
        "b.py": "def run(x):\n    return x.process()\n",
    }
    assert ("b.run", "a.A.process", "likely") in edges(graph_of(files))
    blocked = graph_of(files, denylist_extra=("process",))
    assert edges(blocked) == set()
    assert reasons(blocked) == {"x.process": "common method name .process()"}


def test_module_level_names_and_missing_repo_symbols() -> None:
    graph = graph_of(
        {
            "pkg/__init__.py": "",
            "pkg/mod.py": """
                import pkg.mod
                from pkg import nothing_here


                class Cfg:
                    pass


                handler = Cfg()


                def run():
                    handler()
                    Cfg.attr.call()
                    pkg.mod.missing()
                    nothing_here()
                    return nested()


                def nested():
                    def inner():
                        return 1
                    return inner()


                run()
                """,
        }
    )
    why = reasons(graph)
    assert why["handler"] == "cannot resolve handler"
    assert why["Cfg.attr.call"] == "cannot resolve Cfg.attr.call"
    assert why["pkg.mod.missing"] == "cannot resolve pkg.mod.missing"
    assert why["nothing_here"] == "cannot resolve nothing_here"
    found = edges(graph)
    assert ("pkg.mod.<module>", "pkg.mod.run", "solid") in found
    assert ("pkg.mod.run", "pkg.mod.nested", "solid") in found
    assert not any(target.endswith("inner") for _, target, _ in found)


def test_skipped_excluded_src_roots_and_collisions() -> None:
    graph = graph_of(
        {
            "src/app/main.py": "from app.util import go\n\ndef main():\n    return go()\n",
            "src/app/util.py": "def go():\n    return 1\n",
            "app/main.py": "x = 1\n",
            "tests/test_main.py": "from app.main import main\n\ndef test():\n    main()\n",
            "broken.py": "def oops(:\n",
        },
        exclude=("tests/**",),
    )
    assert graph.skipped == ["broken.py"]
    assert "app.main" in graph.modules
    assert graph.modules["app.main"].path == "app/main.py"
    assert graph.modules["src.app.main"].path == "src/app/main.py"
    assert ("app.util.go" in graph.symbols) is True
    assert not any(name.startswith("tests") for name in graph.modules)
    configured = graph_of({"lib/x/a.py": "def f():\n    return 1\n"}, src_roots=("lib",))
    assert "x.a" in configured.modules


def test_module_name_collision_suffix() -> None:
    graph = graph_of(
        {"a.py": "x = 1\n", "b.a.py": "y = 1\n", "b/a.py": "z = 1\n"}, src_roots=("b",)
    )
    assert sorted(graph.modules) == ["a", "b.a", "b.a_"]


def test_self_recursion_is_not_an_edge() -> None:
    graph = graph_of({"r.py": "def fact(n):\n    return n * fact(n - 1)\n"})
    assert graph.edges == {}


def test_edge_counts_accumulate() -> None:
    graph = graph_of({"m.py": "def a():\n    b()\n    b()\n\ndef b():\n    return 1\n"})
    assert graph.edges[Edge("m.a", "m.b", EdgeKind.SOLID)] == 2


def test_reexport_loops_stop() -> None:
    graph = graph_of(
        {
            "a.py": "from b import thing\n",
            "b.py": "from a import thing\n",
            "c.py": "from a import thing\n\ndef run():\n    return thing()\n",
        }
    )
    assert reasons(graph) == {"thing": "cannot resolve thing"}


def test_signatures_and_inferred_returns() -> None:
    source = textwrap.dedent(
        """
        def typed(items: list[int], *, rate: float = 0.2) -> float:
            return 1.0

        def plain(a, /, b, *args, c, **kw):
            if a:
                return None
            if b:
                return Decimal(a)
            if c:
                return helper(a)
            return

        def nothing():
            pass

        def gen():
            yield 1

        def many(x):
            if x == 1:
                return [x]
            if x == 2:
                return {x: x}
            if x == 3:
                return f"{x}"
            return x > 0

        def math(x):
            def inner():
                return "nested returns are ignored"
            if x:
                return x * 0.5
            if not x:
                return not x
            if x is None:
                return x * 2
            return (lambda: 1)()

        class Box:
            def __init__(self, size):
                self.size = size

            @staticmethod
            def build(size):
                return Box(size)

            def area(self):
                return self.size * self.size
        """
    ).lstrip("\n")
    info = parse_module(source.encode(), "m.py", "m", False)
    assert info is not None
    sig = {sid.removeprefix("m."): s.signature for sid, s in info.symbols.items()}
    assert sig["typed"] == "(items: list[int], *, rate: float) → float"
    assert sig["plain"] == "(a, b, *args, c, **kw) → ~None | Decimal | helper()"
    assert sig["nothing"] == "() → None"
    assert sig["gen"] == "() → ~generator"
    assert sig["many"] == "(x) → ~list | dict | str | ..."
    assert sig["math"] == "(x) → ~float | bool | x | ..."
    assert sig["Box"] == "(...) → Box"
    assert sig["Box.__init__"] == "(size) → Box"
    assert sig["Box.build"] == "(size) → ~Box"
    assert sig["Box.area"] == "() → ~self.size"


def test_call_arguments_are_recorded_per_edge() -> None:
    graph = graph_of(
        {
            "m.py": """
                def callee(a, b=1, **kw):
                    return a

                def caller(items, extra):
                    callee(items, b=2, **extra)
                    callee(items[0])
                """
        }
    )
    edge = Edge("m.caller", "m.callee", EdgeKind.SOLID)
    assert graph.edge_args[edge] == [(5, "items, b=2, **extra"), (6, "items[0]")]
