"""Self-contained, offline HTML viewer with the bundled, pinned mermaid.js.

The page makes no network requests (a Content-Security-Policy blocks them). It has pan and
zoom (buttons, wheel, pinch, drag, keys), opens fitted, finds nodes, and toggles the
clean/sketch style and the light/dark theme.
"""

from __future__ import annotations

import json
import re
from functools import cache
from html import escape
from importlib import resources

from codepicture import __version__
from codepicture.external import CATEGORIES
from codepicture.models import View
from codepicture.render.mermaid import CLASS_DEFS, render_mermaid
from codepicture.textsafe import clean

MERMAID_VERSION = "12.4.1"
MERMAID_SHA256 = "9b5293fd4b93ee841010d1089147c585d2a29a7f9605070d2a0d8d3c32f90820"
CSP = (
    "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
    "img-src data:; font-src data:"
)


@cache
def mermaid_js() -> str:
    """The bundled mermaid.min.js, safe to inline in a <script> element."""
    source = (resources.files("codepicture") / "assets" / "mermaid.min.js").read_text("utf-8")
    return re.sub(r"</(script)", r"<\\/\1", source, flags=re.IGNORECASE)


def _json_for_script(data: object) -> str:
    return (
        json.dumps(data, ensure_ascii=False)
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
        .replace("&", "\\u0026")
    )


def _swatch_css(class_def: str) -> str:
    """Turn a Mermaid classDef (fill/stroke) into CSS for a legend swatch."""
    names = {"fill": "background", "stroke": "border-color"}
    rules = []
    for item in class_def.split(","):
        key, _, value = item.partition(":")
        if key in names:
            rules.append(f"{names[key]}: {value};")
    return " ".join(rules)


def _legend(view: View) -> str:
    items = []
    if view.kind == "diff":
        for name in ("added", "changed", "deleted"):
            items.append(f'<span class="swatch {name}"></span>{name}')
    items.append('<span class="swatch collapsed"></span>collapsed')
    items.append('<span class="line solid"></span>call')
    items.append('<span class="line dashed"></span>likely (matched by unique method name)')
    if view.kind == "diff":
        items.append(
            "edge label: arguments at the call site, then the callee's signature; "
            "<code>~</code> marks a return type inferred from return statements"
        )
    if view.kind == "map":
        items.append('<span class="line dotted"></span>import only')
    used = {category for node in view.nodes for category in node.categories}
    for name, style in CATEGORIES.items():
        if name in used:
            items.append(
                f'<span class="swatch hex ext_{name}"></span>{style.icon} '
                f'<span title="{escape(style.description)}">{escape(style.title)}</span>'
            )
    return "".join(f"<li>{item}</li>" for item in items)


def _text(value: str) -> str:
    """Repository text for the page: visible characters only, HTML-escaped."""
    return escape(clean(value))


def _external_table(view: View) -> str:
    if not view.external:
        return ""
    rows = "".join(
        f"<tr><td>{CATEGORIES[row.category].icon} {_text(CATEGORIES[row.category].title)}</td>"
        f"<td><code>{_text(row.node)}</code></td><td><code>{_text(row.detail)}</code></td>"
        f"<td><code>{_text(row.call)}</code></td><td><code>{_text(row.where)}</code></td></tr>"
        for row in view.external
    )
    return (
        f"<details><summary>External interactions ({len(view.external)})</summary>"
        "<table><thead><tr><th>Kind</th><th>In</th><th>What</th><th>Call</th><th>Where</th>"
        f"</tr></thead><tbody>{rows}</tbody></table></details>"
    )


def _overflow_table(view: View) -> str:
    if not view.overflow:
        return ""
    group_header = "Module" if view.kind == "diff" else "Collapsed into"
    rows = "".join(
        f"<tr><td><code>{_text(row.label)}</code></td><td>{_text(row.group)}</td>"
        f"<td>{_text(row.status.value)}</td><td>{_text(row.role)}</td></tr>"
        for row in view.overflow
    )
    return (
        f"<details><summary>{len(view.overflow)} collapsed nodes</summary>"
        f"<table><thead><tr><th>Node</th><th>{group_header}</th><th>Status</th>"
        f"<th>Role</th></tr></thead><tbody>{rows}</tbody></table></details>"
    )


def _unresolved_table(view: View) -> str:
    examples = view.unresolved.examples
    if not examples:
        return ""
    rows = "".join(
        f"<tr><td><code>{_text(item.path)}:{item.call.line}</code></td>"
        f"<td><code>{_text(item.call.text)}()</code></td><td>{_text(item.reason)}</td></tr>"
        for item in examples
    )
    return (
        f"<details><summary>Unresolved calls (first {len(examples)})</summary>"
        "<table><thead><tr><th>Where</th><th>Call</th><th>Why</th></tr></thead>"
        f"<tbody>{rows}</tbody></table></details>"
    )


def render_html(view: View, style: str = "clean", *, labels: bool = True) -> str:
    diagram = render_mermaid(view, "clean", comments=False, labels=labels)
    data = {
        "diagrams": {
            "on": render_mermaid(view, "clean", comments=False, labels=True),
            "off": render_mermaid(view, "clean", comments=False, labels=False),
        },
        "labels": labels,
        "style": style,
    }
    footer = "".join(f"<li>{_text(line)}</li>" for line in view.footer_lines())
    swatches = "\n".join(
        [f".swatch.{name} {{ {_swatch_css(css)} }}" for name, css in CLASS_DEFS.items()]
        + [
            f".swatch.ext_{name} {{ background: {style.stroke}; border-color: {style.stroke}; }}"
            for name, style in CATEGORIES.items()
        ]
    )
    values = {
        "CSP": CSP,
        "TITLE": _text(view.title),
        "KIND": escape(view.kind),
        "SWATCHES": swatches,
        "LEGEND": _legend(view),
        "FOOTER": footer,
        "EXTERNAL": _external_table(view),
        "OVERFLOW": _overflow_table(view),
        "UNRESOLVED": _unresolved_table(view),
        "SOURCE": escape(diagram),
        "VERSIONS": f"codepicture {__version__}, Mermaid {MERMAID_VERSION}",
        "DATA": _json_for_script(data),
        "APP": _APP_JS,
        "MERMAID": mermaid_js(),
    }
    # One pass, so text inserted for one placeholder is never scanned for another.
    return re.sub(r"%%([A-Z]+)%%", lambda match: values[match.group(1)], _TEMPLATE)


_TEMPLATE = """<!DOCTYPE html>
<html lang="en" data-theme="light">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="%%CSP%%">
<title>CodePicture %%KIND%%: %%TITLE%%</title>
<style>
:root { --bg: #ffffff; --fg: #1f2328; --muted: #59636e; --panel: #f6f8fa;
  --border: #d1d9e0; --accent: #0969da; }
[data-theme="dark"] { --bg: #0d1117; --fg: #e6edf3; --muted: #9198a1; --panel: #151b23;
  --border: #3d444d; --accent: #4493f8; }
* { box-sizing: border-box; }
html, body { height: 100%; margin: 0; }
body { display: flex; flex-direction: column; background: var(--bg); color: var(--fg);
  font: 14px/1.45 system-ui, -apple-system, "Segoe UI", sans-serif; }
header { display: flex; flex-wrap: wrap; gap: 8px 16px; align-items: center;
  padding: 8px 12px; border-bottom: 1px solid var(--border); background: var(--panel); }
header .title { flex: 1 1 320px; min-width: 0; }
header .title span { color: var(--muted); }
.toolbar { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; }
button, input { font: inherit; color: var(--fg); background: var(--bg);
  border: 1px solid var(--border); border-radius: 6px; padding: 3px 10px; }
button { cursor: pointer; min-width: 34px; }
button:hover { border-color: var(--accent); }
button:focus-visible, input:focus-visible, #viewport:focus-visible {
  outline: 2px solid var(--accent); outline-offset: 1px; }
#zoom-level { min-width: 48px; text-align: center; font-variant-numeric: tabular-nums; }
#search { width: 180px; }
#search-count { color: var(--muted); min-width: 70px; }
#viewport { position: relative; flex: 1 1 auto; overflow: hidden; cursor: grab;
  touch-action: none; background: var(--bg); }
#viewport.dragging { cursor: grabbing; }
#canvas { position: absolute; left: 0; top: 0; transform-origin: 0 0; }
#canvas svg { display: block; max-width: none !important; }
#status { position: absolute; left: 12px; top: 10px; color: var(--muted); }
#status.error { color: #cf222e; white-space: pre-wrap; }
g.cp-match { filter: drop-shadow(0 0 4px var(--accent)) drop-shadow(0 0 8px var(--accent)); }
footer { max-height: 38vh; overflow: auto; padding: 8px 12px; border-top: 1px solid var(--border);
  background: var(--panel); }
footer ul { margin: 4px 0; padding-left: 18px; }
ul.legend { list-style: none; padding: 0; display: flex; flex-wrap: wrap; gap: 4px 16px; }
ul.legend li { display: flex; align-items: center; gap: 6px; }
.swatch { display: inline-block; width: 14px; height: 14px; border: 2px solid; border-radius: 3px; }
%%SWATCHES%%
.swatch.hex { width: 16px; border-radius: 0;
  clip-path: polygon(25% 0, 75% 0, 100% 50%, 75% 100%, 25% 100%, 0 50%); }
.line { display: inline-block; width: 26px; border-top: 2px solid var(--fg); }
.line.dashed { border-top-style: dashed; }
.line.dotted { border-top-style: dotted; }
table { border-collapse: collapse; margin: 6px 0; }
th, td { border: 1px solid var(--border); padding: 2px 8px; text-align: left; }
pre { white-space: pre-wrap; background: var(--bg); padding: 8px; border-radius: 6px; }
.versions { color: var(--muted); font-size: 12px; }
</style>
</head>
<body>
<header>
  <div class="title"><strong>CodePicture</strong> <span>%%TITLE%%</span></div>
  <div class="toolbar" role="toolbar" aria-label="Diagram controls">
    <button id="zoom-out" type="button" title="Zoom out (-)" aria-label="Zoom out">&minus;</button>
    <span id="zoom-level" aria-live="polite">100%</span>
    <button id="zoom-in" type="button" title="Zoom in (+)" aria-label="Zoom in">+</button>
    <button id="zoom-fit" type="button" title="Fit to window (0)">Fit</button>
    <button id="zoom-reset" type="button" title="Actual size">100%</button>
    <input id="search" type="search" placeholder="Find node" aria-label="Find node"
      title="Enter jumps to the next match">
    <span id="search-count" aria-live="polite"></span>
    <button id="style-toggle" type="button" title="Switch between clean and sketch">Style</button>
    <button id="labels-toggle" type="button" title="Show or hide call arguments and signatures on edges">Labels</button>
    <button id="theme-toggle" type="button" title="Switch light and dark">Dark</button>
  </div>
</header>
<main id="viewport" tabindex="0" aria-label="Diagram. Drag to pan, wheel or +/- to zoom.">
  <div id="canvas"></div>
  <div id="status">Rendering&hellip;</div>
</main>
<footer>
  <ul class="legend">%%LEGEND%%</ul>
  <ul class="stats">%%FOOTER%%</ul>
  %%EXTERNAL%%
  %%OVERFLOW%%
  %%UNRESOLVED%%
  <details><summary>Mermaid source</summary><pre>%%SOURCE%%</pre></details>
  <div class="versions">%%VERSIONS%%</div>
</footer>
<script type="application/json" id="cp-data">%%DATA%%</script>
<script>%%MERMAID%%</script>
<script>%%APP%%</script>
</body>
</html>
"""

_APP_JS = r"""
(function () {
  "use strict";
  var data = JSON.parse(document.getElementById("cp-data").textContent);
  var viewport = document.getElementById("viewport");
  var canvas = document.getElementById("canvas");
  var status = document.getElementById("status");
  var zoomLabel = document.getElementById("zoom-level");
  var search = document.getElementById("search");
  var searchCount = document.getElementById("search-count");
  var styleButton = document.getElementById("style-toggle");
  var themeButton = document.getElementById("theme-toggle");
  var labelsButton = document.getElementById("labels-toggle");
  var labels = !!data.labels;
  var MIN = 0.1, MAX = 8, STEP = 1.25;
  var state = { scale: 1, x: 0, y: 0, w: 0, h: 0 };
  var look = data.style === "sketch" ? "handDrawn" : "classic";
  var theme = "light";
  var renders = 0;
  var matches = [], matchIndex = -1;

  function clamp(value) { return Math.min(MAX, Math.max(MIN, value)); }
  function apply() {
    canvas.style.transform =
      "translate(" + state.x + "px," + state.y + "px) scale(" + state.scale + ")";
    zoomLabel.textContent = Math.round(state.scale * 100) + "%";
  }
  function center() { return { x: viewport.clientWidth / 2, y: viewport.clientHeight / 2 }; }
  function zoomAt(factor, px, py) {
    var next = clamp(state.scale * factor);
    var k = next / state.scale;
    state.x = px - k * (px - state.x);
    state.y = py - k * (py - state.y);
    state.scale = next;
    apply();
  }
  function zoomBy(factor) { var c = center(); zoomAt(factor, c.x, c.y); }
  function fit() {
    if (!state.w || !state.h) { return; }
    var pad = 24;
    var s = Math.min((viewport.clientWidth - pad) / state.w,
                     (viewport.clientHeight - pad) / state.h, 2);
    state.scale = clamp(s);
    state.x = (viewport.clientWidth - state.w * state.scale) / 2;
    state.y = (viewport.clientHeight - state.h * state.scale) / 2;
    apply();
  }
  function actualSize() {
    var c = center();
    var px = (c.x - state.x) / state.scale, py = (c.y - state.y) / state.scale;
    state.scale = 1;
    state.x = c.x - px;
    state.y = c.y - py;
    apply();
  }

  function render() {
    renders += 1;
    status.textContent = "Rendering\u2026";
    status.className = "";
    styleButton.textContent = "Style: " + (look === "handDrawn" ? "sketch" : "clean");
    themeButton.textContent = theme === "dark" ? "Light" : "Dark";
    labelsButton.textContent = "Labels: " + (labels ? "on" : "off");
    mermaid.initialize({
      startOnLoad: false,
      securityLevel: "strict",
      theme: theme === "dark" ? "dark" : "default",
      look: look,
      maxTextSize: 5000000,
      maxEdges: 20000,
      flowchart: { useMaxWidth: false }
    });
    return mermaid.render("cp-svg-" + renders, labels ? data.diagrams.on : data.diagrams.off).then(function (out) {
      canvas.innerHTML = out.svg;
      var svg = canvas.querySelector("svg");
      var box = svg.viewBox && svg.viewBox.baseVal;
      var rect = svg.getBoundingClientRect();
      state.w = (box && box.width) || rect.width / state.scale;
      state.h = (box && box.height) || rect.height / state.scale;
      svg.setAttribute("width", state.w);
      svg.setAttribute("height", state.h);
      svg.style.maxWidth = "none";
      status.textContent = "";
      fit();
      runSearch(false);
    }).catch(function (err) {
      status.className = "error";
      status.textContent = "Could not render the diagram: " + (err && err.message || err);
    });
  }

  function focusNode(el) {
    var v = viewport.getBoundingClientRect();
    var r = el.getBoundingClientRect();
    var cx = r.left + r.width / 2 - v.left, cy = r.top + r.height / 2 - v.top;
    var px = (cx - state.x) / state.scale, py = (cy - state.y) / state.scale;
    state.scale = Math.max(state.scale, 1);
    var c = center();
    state.x = c.x - px * state.scale;
    state.y = c.y - py * state.scale;
    apply();
  }
  function runSearch(jump) {
    matches.forEach(function (el) { el.classList.remove("cp-match"); });
    matches = [];
    matchIndex = -1;
    var q = search.value.trim().toLowerCase();
    if (!q) { searchCount.textContent = ""; return; }
    canvas.querySelectorAll("g.node, g.rough-node").forEach(function (el) {
      if ((el.textContent || "").toLowerCase().indexOf(q) !== -1) { matches.push(el); }
    });
    matches.forEach(function (el) { el.classList.add("cp-match"); });
    searchCount.textContent = matches.length + (matches.length === 1 ? " match" : " matches");
    if (jump && matches.length) { matchIndex = 0; focusNode(matches[0]); }
  }
  function nextMatch() {
    if (!matches.length) { return; }
    matchIndex = (matchIndex + 1) % matches.length;
    focusNode(matches[matchIndex]);
  }

  document.getElementById("zoom-in").addEventListener("click", function () { zoomBy(STEP); });
  document.getElementById("zoom-out").addEventListener("click", function () { zoomBy(1 / STEP); });
  document.getElementById("zoom-fit").addEventListener("click", fit);
  document.getElementById("zoom-reset").addEventListener("click", actualSize);
  styleButton.addEventListener("click", function () {
    look = look === "handDrawn" ? "classic" : "handDrawn";
    render();
  });
  labelsButton.addEventListener("click", function () {
    labels = !labels;
    render();
  });
  themeButton.addEventListener("click", function () {
    theme = theme === "dark" ? "light" : "dark";
    document.documentElement.setAttribute("data-theme", theme);
    render();
  });
  search.addEventListener("input", function () { runSearch(true); });
  search.addEventListener("keydown", function (e) {
    if (e.key === "Enter") { e.preventDefault(); nextMatch(); }
  });

  viewport.addEventListener("wheel", function (e) {
    e.preventDefault();
    var v = viewport.getBoundingClientRect();
    var speed = e.ctrlKey ? 0.01 : 0.0015;
    zoomAt(Math.exp(-e.deltaY * speed), e.clientX - v.left, e.clientY - v.top);
  }, { passive: false });

  var pointers = new Map();
  var pinch = null;
  viewport.addEventListener("pointerdown", function (e) {
    viewport.setPointerCapture(e.pointerId);
    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    viewport.classList.add("dragging");
  });
  viewport.addEventListener("pointermove", function (e) {
    var prev = pointers.get(e.pointerId);
    if (!prev) { return; }
    var now = { x: e.clientX, y: e.clientY };
    pointers.set(e.pointerId, now);
    if (pointers.size === 1) {
      state.x += now.x - prev.x;
      state.y += now.y - prev.y;
      apply();
      return;
    }
    var pts = Array.from(pointers.values()).slice(0, 2);
    var dist = Math.hypot(pts[0].x - pts[1].x, pts[0].y - pts[1].y);
    var v = viewport.getBoundingClientRect();
    var mid = { x: (pts[0].x + pts[1].x) / 2 - v.left, y: (pts[0].y + pts[1].y) / 2 - v.top };
    if (pinch && pinch.dist > 0) {
      state.x += mid.x - pinch.mid.x;
      state.y += mid.y - pinch.mid.y;
      zoomAt(dist / pinch.dist, mid.x, mid.y);
    }
    pinch = { dist: dist, mid: mid };
  });
  function release(e) {
    pointers.delete(e.pointerId);
    if (pointers.size < 2) { pinch = null; }
    if (!pointers.size) { viewport.classList.remove("dragging"); }
  }
  viewport.addEventListener("pointerup", release);
  viewport.addEventListener("pointercancel", release);

  document.addEventListener("keydown", function (e) {
    var tag = (e.target && e.target.tagName) || "";
    if (tag === "INPUT" || tag === "TEXTAREA" || e.ctrlKey || e.metaKey || e.altKey) { return; }
    var pan = 60;
    switch (e.key) {
      case "+": case "=": zoomBy(STEP); break;
      case "-": case "_": zoomBy(1 / STEP); break;
      case "0": fit(); break;
      case "ArrowLeft": state.x += pan; apply(); break;
      case "ArrowRight": state.x -= pan; apply(); break;
      case "ArrowUp": state.y += pan; apply(); break;
      case "ArrowDown": state.y -= pan; apply(); break;
      default: return;
    }
    e.preventDefault();
  });
  window.addEventListener("resize", function () { if (state.w) { fit(); } });

  render();
})();
"""
