"""Reading and writing files for epsm_core.

This module opens files and decodes or encodes their formats. The domain
modules decide what the contents mean and call these functions: the runner
decides which receipts to write, the diagnostics module decides how to read an
EnergyPlus error log, and so on. Text is read and written as UTF-8.

Examples
--------
>>> from pathlib import Path
>>> from tempfile import TemporaryDirectory
>>> from epsm_core.io import read_json, write_json
>>> with TemporaryDirectory() as folder:
...     path = write_json(Path(folder) / "receipt.json", {"accepted": True})
...     read_json(path)
{'accepted': True}
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

__all__ = [
    "connect_sql_readonly",
    "fetch_json",
    "file_sha256",
    "open_log",
    "read_json",
    "read_text",
    "source_tree_sha256",
    "write_csv",
    "write_json",
    "write_text",
    "write_xlsx",
]


def read_text(path, *, errors=None, missing=None):
    """Return a UTF-8 text file's content.

    Parameters
    ----------
    path : path-like
        File to read.
    errors : str, optional
        Decoding error handler, such as ``"replace"`` for EnergyPlus logs.
    missing : str, optional
        Returned when the file does not exist. By default a missing file
        raises ``FileNotFoundError``.

    Returns
    -------
    str
        The decoded text.
    """
    path = Path(path)
    if missing is not None and not path.exists():
        return missing
    return path.read_text(encoding="utf-8", errors=errors)


def read_json(path):
    """Decode a UTF-8 JSON file, or a GeoJSON/epJSON document, and return its value."""
    return json.loads(read_text(path))


def write_text(path, text):
    """Write UTF-8 text and return the path."""
    path = Path(path)
    path.write_text(text, encoding="utf-8")
    return path


def write_json(path, value, *, indent=2, sort_keys=False, allow_nan=True, final_newline=False):
    """Write ``value`` as indented JSON and return the path.

    Parameters
    ----------
    path : path-like
        Target file.
    value : object
        JSON-serialisable value.
    indent : int, default 2
        Indentation passed to :func:`json.dumps`.
    sort_keys : bool, default False
        Sort object keys, for reproducible schema files.
    allow_nan : bool, default True
        ``False`` refuses NaN and infinity, as strict JSON requires.
    final_newline : bool, default False
        End the file with a newline.

    Returns
    -------
    pathlib.Path
        The written file.
    """
    text = json.dumps(value, indent=indent, sort_keys=sort_keys, allow_nan=allow_nan)
    return write_text(path, text + ("\n" if final_newline else ""))


def write_csv(path, frame):
    """Write a pandas DataFrame as CSV, index included, and return the path."""
    frame.to_csv(path)
    return Path(path)


def write_xlsx(path, sheets):
    """Write an Excel workbook and return the path.

    Parameters
    ----------
    path : path-like
        Target ``.xlsx`` file.
    sheets : iterable of (str, pandas.DataFrame, bool)
        Sheet name, table and whether to write its index, in sheet order.
    """
    import pandas as pd

    with pd.ExcelWriter(path) as writer:
        for name, frame, index in sheets:
            frame.to_excel(writer, sheet_name=name, index=index)
    return Path(path)


def open_log(path):
    """Open a UTF-8 text log for writing; the caller closes it (use ``with``)."""
    return Path(path).open("w", encoding="utf-8")


def file_sha256(path):
    """Hash a file with SHA-256 in bounded memory and return the hex digest.

    Examples
    --------
    >>> from pathlib import Path
    >>> from tempfile import TemporaryDirectory
    >>> from epsm_core.io import file_sha256
    >>> with TemporaryDirectory() as folder:
    ...     path = Path(folder) / "sample"
    ...     _ = path.write_bytes(b"abc")
    ...     file_sha256(path)[:16]
    'ba7816bf8f01cfea'
    """
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def source_tree_sha256(root, *, separator=b""):
    """Hash every ``*.py`` file under ``root``, by sorted relative path and raw bytes.

    Parameters
    ----------
    root : path-like
        Folder to fingerprint.
    separator : bytes, default b""
        Written after each path and after each file's bytes. Callers keep the
        separator they have always used, so recorded fingerprints stay stable.

    Returns
    -------
    str
        Hex SHA-256 digest.
    """
    root = Path(root)
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*.py")):
        digest.update(path.relative_to(root).as_posix().encode() + separator)
        digest.update(path.read_bytes() + separator)
    return digest.hexdigest()


def connect_sql_readonly(path):
    """Open an existing SQLite file read-only.

    ``sqlite3.connect`` would create a missing file; the read-only URI refuses
    it instead. Use the connection as a context manager, as with
    :func:`sqlite3.connect`.
    """
    return sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)


def fetch_json(request, *, timeout):
    """Send a ``urllib`` request and decode the JSON response."""
    from urllib.request import urlopen

    with urlopen(request, timeout=timeout) as response:
        return json.load(response)
