from __future__ import annotations

import textwrap

import pytest

from codepicture.cli import main
from codepicture.config import ConfigError, config_from_mapping
from codepicture.denylist import build_denylist
from codepicture.diff_mapper import DiffGraph, build_diff_graph
from codepicture.external import CATEGORIES, classify, program_name
from codepicture.git import FileHunks
from codepicture.models import (
    CallSite,
    ChangeStatus,
    EdgeKind,
    ExternalRow,
    Graph,
    ReceiverKind,
    View,
    ViewEdge,
    ViewNode,
)
from codepicture.render.html import render_html
from codepicture.render.mermaid import node_text, render_mermaid
from codepicture.resolver import build_graph
from codepicture.selector import select_diff, select_map
from tests.conftest import GitRepo

DENY = build_denylist()


def graph_of(files: dict[str, str]) -> Graph:
    return build_graph(
        {path: textwrap.dedent(text).lstrip("\n").encode() for path, text in files.items()},
        exclude=(),
        src_roots=(),
        denylist=DENY,
    )


def uses(graph: Graph) -> set[tuple[str, str, str]]:
    return {(use.caller, use.category, use.detail) for use in graph.external}


SERVICE = {
    "svc.py": """
        import os
        import subprocess as sp
        import sqlite3
        from os import environ
        from pathlib import Path

        import requests
        from requests import HTTPError

        def fetch(url):
            try:
                return requests.get(url).json()
            except HTTPError:
                raise HTTPError("boom")

        def tools(cmd):
            sp.run(["/usr/bin/git", "status"])
            sp.check_call("docker.exe ps")
            sp.run(cmd)
            sp.run("ls -la", shell=True)
            sp.run(["bash", "-c", "echo hi"])
            sp.Popen(["./deploy.sh"])
            os.system("make")
            os.execvp("ssh", ["ssh"])
            sp.list2cmdline(["a"])

        def files(path):
            with open(path) as handle:
                handle.read()
            Path(path).write_text("x")
            path.read_bytes()
            os.path.join("a", "b")

        def settings():
            token = os.environ["TOKEN"]
            home = environ["HOME"]
            key = environ[token]
            return os.getenv("DEBUG"), os.environ.copy(), home, key

        def db():
            return sqlite3.connect("app.db")

        def pure(environ, open):
            environ["X"]
            open("y")
            return helper()

        def helper():
            return 1

        MODE = os.getenv("MODE")
        """,
}


def test_detects_each_category() -> None:
    graph = graph_of(SERVICE)
    assert uses(graph) == {
        ("svc.fetch", "network", "requests.get"),
        ("svc.tools", "process", "git"),
        ("svc.tools", "process", "docker"),
        ("svc.tools", "process", "subprocess.run"),
        ("svc.tools", "shell", "ls"),
        ("svc.tools", "shell", "bash"),
        ("svc.tools", "shell", "deploy.sh"),
        ("svc.tools", "shell", "make"),
        ("svc.tools", "process", "ssh"),
        ("svc.files", "file", "open"),
        ("svc.files", "file", ".write_text()"),
        ("svc.files", "file", ".read_bytes()"),
        ("svc.settings", "env", "$TOKEN"),
        ("svc.settings", "env", "$HOME"),
        ("svc.settings", "env", "os.environ"),
        ("svc.settings", "env", "$DEBUG"),
        ("svc.settings", "env", "os.environ.copy"),
        ("svc.db", "database", "sqlite3.connect"),
        ("svc.<module>", "env", "$MODE"),
    }


def test_repo_module_named_like_a_library_is_not_external() -> None:
    graph = graph_of(
        {
            "requests.py": "def get(url):\n    return url\n",
            "app.py": "import requests\n\ndef go():\n    return requests.get('u')\n",
        }
    )
    assert graph.external == []


def test_classify_and_program_name() -> None:
    call = CallSite("m.f", ReceiverKind.CHAIN, ("touch",), 1, "x.touch")
    assert classify("", call) == ("file", ".touch()")
    assert classify("", CallSite("m.f", ReceiverKind.SELF, ("touch",), 1, "self.touch")) is None
    assert classify("shutil.which", call) is None
    assert classify("json.dumps", call) is None
    assert program_name("") == ""
    assert program_name("C:\\Tools\\Git.EXE status") == "Git"
    assert list(CATEGORIES) == ["network", "process", "shell", "file", "database", "env"]


def test_diff_view_marks_added_and_deleted_nodes() -> None:
    base = graph_of({"a.py": "import os\n\ndef gone():\n    os.system('rm')\n"})
    head = graph_of(
        {
            "a.py": "import requests\n\ndef new():\n    return requests.post('u')\n\n\ndef main():\n    return new()\n"
        }
    )
    hunks = {"a.py": FileHunks(old={1, 2, 3, 4}, new={1, 2, 3, 4})}
    dg = build_diff_graph(base, head, {"a.py"}, hunks, set(), DENY)
    view = select_diff(dg, max_nodes=40, depth=1, title="t")
    by_id = {node.id: node for node in view.nodes}
    assert by_id["a.gone"].external == (("shell", ("rm",)),)
    assert by_id["a.new"].external == (("network", ("requests.post",)),)
    assert [row.category for row in view.external] == ["network", "shell"]
    assert view.external[1].node == "a.gone()"
    hidden = select_diff(dg, max_nodes=40, depth=1, title="t", external=False)
    assert hidden.external == [] and all(not node.external for node in hidden.nodes)


def test_diff_view_collapsed_box_gets_icons() -> None:
    graph = graph_of(
        {
            "a.py": "import b\n\ndef top():\n    return b.one() + b.two()\n",
            "b.py": "import socket\n\ndef one():\n    return socket.socket()\n\n"
            "def two():\n    return 2\n",
        }
    )
    dg = DiffGraph(graph=graph, status={"a.top": ChangeStatus.CHANGED})
    view = select_diff(dg, max_nodes=1, depth=1, title="t")
    box = next(node for node in view.nodes if node.collapsed)
    assert box.external == (("network", ("socket.socket",)),)


def test_map_view_aggregates_by_module() -> None:
    graph = graph_of(SERVICE)
    view = select_map(graph, max_nodes=40, title="map")
    (node,) = view.nodes
    assert node.categories == ("network", "process", "shell", "file", "database", "env")
    assert view.external[0].node == "svc.fetch()"
    assert any(row.node == "svc (module-level code)" for row in view.external)
    assert "19 external interactions: 1 network" in view.footer_lines()[-1]


def external_view() -> View:
    return View(
        kind="diff",
        title="t",
        nodes=[
            ViewNode(
                "a.run",
                "run()",
                "a",
                ChangeStatus.CHANGED,
                external=(("process", ("git", "docker", "kubectl", "helm")), ("env", ("$X",))),
            ),
            ViewNode("a.main", "main()", "a"),
        ],
        edges=[ViewEdge("a.main", "a.run", EdgeKind.SOLID, ("no args", "() → None"))],
        external=[
            ExternalRow("process", "a.run()", "git", "subprocess.run", "a.py:3"),
            ExternalRow("env", "a.run()", "$X", "os.environ", "a.py:4"),
        ],
    )


def test_mermaid_external_nodes_edges_and_styles() -> None:
    text = render_mermaid(external_view())
    assert '  n0["⚙️ 🔑 run()"]:::changed' in text
    assert '    x_process{{"⚙️ External tool"}}:::ext_process' in text
    assert '  n0 ==>|"git<br>docker<br>kubectl<br>+1 more"| x_process' in text
    assert '  n0 ==>|"$X"| x_env' in text
    assert "  classDef ext_process fill:#f9f0ff,stroke:#531dab" in text
    assert "  linkStyle 1 stroke:#531dab,stroke-width:2px,color:#531dab" in text
    assert "  linkStyle 2 stroke:#44546a" in text
    assert "x_network" not in text and "ext_network" not in text
    assert "%% 2 external interactions: 1 process, 1 env" in text
    bare = render_mermaid(external_view(), labels=False)
    assert "  n0 ==> x_process" in bare
    assert node_text(ViewNode("x", "x()", "")) == "x()"


def test_html_external_legend_and_table() -> None:
    page = render_html(external_view())
    assert "External interactions (2)" in page
    assert '<span class="swatch hex ext_process"></span>' in page
    assert 'ext_network"></span>' not in page
    assert "<td><code>a.py:3</code></td>" in page
    assert ".swatch.ext_network { background: #0958d9;" in page


def test_config_and_cli_flag(repo: GitRepo, capsys: pytest.CaptureFixture[str]) -> None:
    assert config_from_mapping({"external": False}).external is False
    with pytest.raises(ConfigError):
        config_from_mapping({"external": "no"})
    repo.write("app.py", "import os\n\ndef run():\n    os.system('make')\n")
    repo.commit()
    assert main(["map", str(repo.root)]) == 0
    assert "x_shell" in capsys.readouterr().out
    assert main(["map", str(repo.root), "--no-external"]) == 0
    assert "x_shell" not in capsys.readouterr().out
