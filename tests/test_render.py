from __future__ import annotations

import hashlib
import json
import re
from importlib import resources
from pathlib import Path

from codepicture.models import (
    CallSite,
    ChangeStatus,
    EdgeKind,
    OverflowRow,
    ReceiverKind,
    Unresolved,
    UnresolvedStats,
    View,
    ViewEdge,
    ViewNode,
)
from codepicture.render.html import MERMAID_SHA256, MERMAID_VERSION, mermaid_js, render_html
from codepicture.render.mermaid import escape_label, render_mermaid

ROOT = Path(__file__).resolve().parent.parent


def sample_view() -> View:
    call = CallSite("billing.calc", ReceiverKind.DOTTED, ("x", "save"), 7, "x.save")
    return View(
        kind="diff",
        title="Diagram for `abc1234` vs `main` </script><b>",
        nodes=[
            ViewNode("billing.calc", "calc()", "billing", ChangeStatus.CHANGED),
            ViewNode("billing.tax", "tax()", "billing", ChangeStatus.ADDED),
            ViewNode("billing.old", "old()", "billing", ChangeStatus.DELETED),
            ViewNode("api.view", 'view["x"] <a>', "api"),
            ViewNode("box:api", "+2 more", "api", collapsed=2),
        ],
        edges=[
            ViewEdge("billing.calc", "billing.tax", EdgeKind.SOLID),
            ViewEdge(
                "api.view",
                "billing.calc",
                EdgeKind.LIKELY,
                (
                    "cart.items, rate=0.2, note='a long argument list'",
                    "(items: list[Item]) → Decimal",
                ),
            ),
            ViewEdge("billing.calc", "billing.old", EdgeKind.SOLID, ("no args", "() → ~int")),
            ViewEdge("box:api", "billing.old", EdgeKind.SOLID),
        ],
        overflow=[
            OverflowRow("a()", "api", ChangeStatus.UNCHANGED, "caller"),
            OverflowRow("b()", "api", ChangeStatus.UNCHANGED, "caller"),
        ],
        unresolved=UnresolvedStats(1, 0, (Unresolved(call, "billing.py", "2 repo methods"),)),
        skipped=[f"bad{i}.py" for i in range(7)],
    )


EXPECTED = """\
%% codepicture diff: Diagram for `abc1234` vs `main` </script><b>
%% 1 call unresolved (1 outgoing, 0 potential callers)
%% 7 files skipped (could not parse): bad0.py, bad1.py, bad2.py, bad3.py, bad4.py, and 2 more
%% 2 nodes collapsed past the node cap
flowchart LR
  subgraph g0["api"]
    n3["view[#quot;x#quot;] #lt;a#gt;"]
    n4(["+2 more"]):::collapsed
  end
  subgraph g1["billing"]
    n0["calc()"]:::changed
    n1["tax()"]:::added
    n2["old()"]:::deleted
  end
  n0 --> n1
  n3 -.->|"likely<br>cart.items, rate=0.2, note='a long ar...<br>(items: list[Item]) → Decimal"| n0
  n0 -->|"no args<br>() → ~int"| n2
  n4 --> n2
  classDef added fill:#d9f7be,stroke:#389e0d,color:#135200
  classDef changed fill:#fff1b8,stroke:#d48806,color:#613400
  classDef deleted fill:#ffccc7,stroke:#cf1322,color:#820014,stroke-dasharray:4 3
  classDef collapsed fill:#f0f0f0,stroke:#8c8c8c,color:#262626,stroke-dasharray:2 2
"""


def test_mermaid_snapshot_clean() -> None:
    assert render_mermaid(sample_view()) == EXPECTED


def test_mermaid_sketch_uses_frontmatter() -> None:
    text = render_mermaid(sample_view(), "sketch", comments=False)
    assert text.startswith("---\nconfig:\n  look: handDrawn\n---\nflowchart LR\n")


def test_mermaid_empty_and_ungrouped() -> None:
    empty = View(kind="diff", title="t", empty_message="No Python functions changed.")
    assert render_mermaid(empty, comments=False) == (
        'flowchart LR\n  empty["No Python functions changed."]\n'
    )
    assert "Nothing to draw." in render_mermaid(View(kind="map", title="t"))
    flat = View(
        kind="map",
        title="t",
        nodes=[ViewNode("a", "a", ""), ViewNode("b", "b", "")],
        edges=[ViewEdge("a", "b", EdgeKind.IMPORT)],
    )
    assert render_mermaid(flat, comments=False) == (
        'flowchart LR\n  n0["a"]\n  n1["b"]\n  n0 -. import .-> n1\n'
    )


def test_escape_label() -> None:
    assert escape_label('#1 "a"\n<b>') == "#35;1 #quot;a#quot; #lt;b#gt;"


def test_html_is_self_contained_and_escaped() -> None:
    page = render_html(sample_view(), "sketch")
    assert page.startswith("<!DOCTYPE html>")
    assert "Content-Security-Policy" in page and "default-src 'none'" in page
    assert "<script src" not in page and "<link" not in page
    # Only our own three script elements close; the data and the title cannot break out.
    assert len(re.findall(r"</script", page, flags=re.IGNORECASE)) == 3
    assert "&lt;/script&gt;&lt;b&gt;" in page
    data = re.search(r'<script type="application/json" id="cp-data">(.*?)</script>', page)
    assert data is not None
    payload = json.loads(data.group(1))
    assert payload["style"] == "sketch"
    assert payload["labels"] is True
    assert payload["diagrams"]["on"].startswith("flowchart LR")  # style applied at render time
    assert '|"likely<br>' in payload["diagrams"]["on"]
    assert "|" not in payload["diagrams"]["off"]
    no_labels = render_mermaid(sample_view(), comments=False, labels=False)
    assert "n3 -. likely .-> n0" in no_labels
    assert "\\u003c" in data.group(1)
    assert 'id="labels-toggle"' in page
    assert f"Mermaid {MERMAID_VERSION}" in page
    for control in ('id="zoom-in"', 'id="zoom-out"', 'id="zoom-fit"', 'id="zoom-reset"'):
        assert control in page
    assert 'id="search"' in page and 'id="style-toggle"' in page and 'id="theme-toggle"' in page
    assert "2 collapsed nodes" in page
    assert "Unresolved calls (first 1)" in page
    assert "<code>x.save()</code>" in page
    assert "swatch changed" in page and "background: #fff1b8;" in page
    assert "import only" not in page


def test_html_map_legend_and_no_tables() -> None:
    view = View(kind="map", title="map", nodes=[ViewNode("a", "a", "")])
    page = render_html(view)
    assert "import only" in page
    assert "swatch changed" not in page
    assert "collapsed nodes" not in page
    assert "Unresolved calls" not in page


def test_bundled_mermaid_matches_pin() -> None:
    raw = (resources.files("codepicture") / "assets" / "mermaid.min.js").read_bytes()
    assert hashlib.sha256(raw).hexdigest() == MERMAID_SHA256
    script = (ROOT / "scripts" / "update_mermaid.py").read_text(encoding="utf-8")
    assert f'MERMAID_VERSION = "{MERMAID_VERSION}"' in script
    assert f'MERMAID_SHA256 = "{MERMAID_SHA256}"' in script
    assert "</script" not in mermaid_js().lower()
    assert (resources.files("codepicture") / "assets" / "MERMAID_LICENSE").is_file()
