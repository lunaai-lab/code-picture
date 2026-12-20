"""External interactions (ADR 0007) in Java, C# and Rust: fixtures in tests/fixtures/external."""

from __future__ import annotations

from pathlib import Path

import pytest

from codepicture.external import CSHARP, JAVA, PYTHON, RUST, classify, first_string
from codepicture.graph import build_graph
from codepicture.languages import LanguageParser
from codepicture.models import CallSite, Graph, ReceiverKind

FIXTURES = Path(__file__).parent / "fixtures" / "external"


def _graph(name: str, language: LanguageParser) -> Graph:
    files = {name: (FIXTURES / name).read_bytes()}
    graph = build_graph(
        files, exclude=(), src_roots=(), denylist=frozenset(), languages=(language,)
    )
    assert graph.skipped == []
    return graph


def _uses(graph: Graph) -> set[tuple[str, str, str]]:
    return {(use.caller, use.category, use.detail) for use in graph.external}


def test_java() -> None:
    pytest.importorskip("tree_sitter_java")
    from codepicture.languages.java import JavaLanguage

    e = "com.acme.ext.Ext"
    assert _uses(_graph("Ext.java", JavaLanguage())) == {
        (e, "network", "java.net.http.HttpClient.newHttpClient"),
        (f"{e}.fetch", "network", "java.net.http.HttpClient.send"),  # field's declared type
        (f"{e}.tools", "process", "git"),
        (f"{e}.tools", "shell", "bash"),
        (f"{e}.tools", "shell", "deploy.sh"),  # Runtime.getRuntime().exec(...)
        (f"{e}.files", "file", "java.nio.file.Files.readString"),  # wildcard import
        (f"{e}.files", "file", "new java.io.FileWriter"),
        (f"{e}.files", "file", "java.io.File.delete"),  # `new File(..)` itself is not I/O
        (f"{e}.db", "database", "java.sql.DriverManager.getConnection"),
        (f"{e}.db", "database", "java.sql.Connection.prepareStatement"),
        (f"{e}.db", "database", "java.sql.Connection.close"),
        (f"{e}.env", "env", "$API_TOKEN"),  # java.lang is implicit
        (f"{e}.env", "env", "$HOME"),  # import static
        ("com.acme.ext.Static.more", "file", "java.nio.file.Files.delete"),
        ("com.acme.ext.Static.more", "process", "docker"),
    }


def test_csharp() -> None:
    pytest.importorskip("tree_sitter_c_sharp")
    from codepicture.languages.csharp import CSharpLanguage

    e = "Acme.Ext.Ext"
    assert _uses(_graph("Ext.cs", CSharpLanguage())) == {
        (e, "network", "new System.Net.Http.HttpClient"),
        (f"{e}.Fetch", "network", "System.Net.Http.HttpClient.GetStringAsync"),
        (f"{e}.Tools", "process", "git"),
        (f"{e}.Tools", "shell", "cmd"),  # ProcessStartInfo { FileName = "cmd.exe" }
        (f"{e}.Files", "file", "System.IO.File.ReadAllText"),
        (f"{e}.Files", "file", "System.IO.File.ReadAllLines"),  # using static
        (f"{e}.Files", "file", "System.IO.Directory.CreateDirectory"),
        (f"{e}.Files", "file", "new System.IO.StreamWriter"),
        (f"{e}.Db", "database", "new Microsoft.Data.Sqlite.SqliteConnection"),
        (f"{e}.Db", "database", "Microsoft.Data.Sqlite.SqliteConnection.Open"),
        (f"{e}.Env", "env", "$API_TOKEN"),
        # the repo's own HttpClient in Acme.Other is not the library one
        ("Acme.Other.User.Go", "file", "System.IO.File.Delete"),
    }


def test_rust() -> None:
    pytest.importorskip("tree_sitter_rust")
    from codepicture.languages.rust import RustLanguage

    assert _uses(_graph("lib.rs", RustLanguage())) == {
        ("lib::Svc::fetch", "network", "reqwest::blocking::get"),
        ("lib::Svc::fetch", "network", "reqwest::Client::get"),  # field type
        ("lib::tools", "process", "git"),
        ("lib::tools", "shell", "bash"),  # builder methods (.arg, .output) are not repeated
        ("lib::files", "file", "std::fs::read_to_string"),
        ("lib::files", "file", "std::fs::File::create"),
        ("lib::files", "file", "std::fs::remove_file"),
        ("lib::db", "database", "rusqlite::Connection::open"),
        ("lib::db", "network", "aws_sdk_s3::Client::new"),
        ("lib::envs", "env", "$API_TOKEN"),
        ("lib::envs", "env", "$HOME"),  # std::env::args is not an env read
    }


def test_tables_and_first_string() -> None:
    call = CallSite("m.f", ReceiverKind.DOTTED, ("x", "read_text"), 1, "x.read_text()")
    assert classify("", call, JAVA) is None, "pathlib-style fallback is Python-only"
    assert classify("", call, PYTHON) == ("file", ".read_text()")
    assert JAVA.lookup("java.lang.ProcessBuilder.start") == ""
    assert JAVA.lookup("java.lang.ProcessBuilder.new") == "process"
    assert JAVA.lookup("com.acme.Thing") is None
    assert JAVA.knows("java.net.Socket") and not JAVA.knows("java.net.Sock")
    assert JAVA.category("java.io.IOException.new") == ""
    assert CSHARP.category("System.IO.Path.Combine") == ""
    assert RUST.category("std::process::Command::arg") == ""
    assert RUST.category("tokio::fs::read") == "file"
    assert first_string('@"C:\\tmp", 1') == "C:\\tmp"
    assert first_string('"a\\"b"') == 'a"b'
    assert first_string("x, y") == ""
