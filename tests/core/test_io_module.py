"""File reading and writing goes through epsm_core.io (core#202)."""

import ast
import json
import sqlite3
from pathlib import Path

import pytest

import epsm_core
from epsm_core.io import (
    connect_sql_readonly,
    file_sha256,
    read_json,
    read_text,
    source_tree_sha256,
    write_json,
)

SOURCE = Path(epsm_core.__file__).parent
FILE_METHODS = {"read_text", "write_text", "read_bytes", "write_bytes", "to_csv", "to_excel"}
MODULE_CALLS = {("json", "load"), ("json", "dump"), ("sqlite3", "connect")}
NAMES = {"open", "urlopen"}


def _file_calls(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Name) and func.id in NAMES:
            yield node.lineno, func.id
        elif isinstance(func, ast.Attribute):
            owner = func.value.id if isinstance(func.value, ast.Name) else None
            if func.attr in FILE_METHODS or (owner, func.attr) in MODULE_CALLS:
                yield node.lineno, func.attr
            elif func.attr == "open" and owner not in {"gzip", "zipfile"}:
                yield node.lineno, "open"


def test_domain_modules_leave_file_access_to_io():
    found = [
        f"{path.relative_to(SOURCE)}:{line} {name}"
        for path in sorted(SOURCE.rglob("*.py"))
        if path.name != "io.py"
        for line, name in _file_calls(path)
    ]
    assert found == []


def test_write_json_keeps_the_receipt_formats(tmp_path):
    value = {"b": 1, "a": [1.5, None]}
    cases = (
        ({}, json.dumps(value, indent=2)),
        ({"final_newline": True}, json.dumps(value, indent=2) + "\n"),
        (
            {"sort_keys": True, "final_newline": True},
            json.dumps(value, indent=2, sort_keys=True) + "\n",
        ),
    )
    for index, (options, expected) in enumerate(cases):
        path = write_json(tmp_path / f"{index}.json", value, **options)
        assert path.read_bytes() == expected.encode()
        assert read_json(path) == value
    with pytest.raises(ValueError):
        write_json(tmp_path / "nan.json", {"x": float("nan")}, allow_nan=False)


def test_missing_text_and_readonly_sql(tmp_path):
    assert read_text(tmp_path / "eplusout.end", missing="") == ""
    with pytest.raises(FileNotFoundError):
        read_text(tmp_path / "eplusout.end")
    with pytest.raises(sqlite3.OperationalError):
        with connect_sql_readonly(tmp_path / "missing.sql") as db:
            db.execute("SELECT 1")
    assert not (tmp_path / "missing.sql").exists()


def test_fingerprints_match_the_previous_recipes(tmp_path):
    import hashlib

    (tmp_path / "b.py").write_bytes(b"x = 1\n")
    (tmp_path / "a").mkdir()
    (tmp_path / "a" / "c.py").write_bytes(b"y = 2\n")
    for separator in (b"", b"\0"):
        digest = hashlib.sha256()
        for path in sorted(tmp_path.rglob("*.py")):
            digest.update(path.relative_to(tmp_path).as_posix().encode() + separator)
            digest.update(path.read_bytes() + separator)
        assert source_tree_sha256(tmp_path, separator=separator) == digest.hexdigest()
    assert file_sha256(tmp_path / "b.py") == hashlib.sha256(b"x = 1\n").hexdigest()
