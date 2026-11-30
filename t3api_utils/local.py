"""Local helpers: filter rows against a CSV, export to CSV or JSON, read files back."""

from __future__ import annotations

import csv
import json
import logging
import os
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

logger = logging.getLogger("t3api_utils")

PRIORITY_FIELDS = (
    "hostname",
    "licenseNumber",
    "retrievedAt",
    "dataModel",
    "index",
    "id",
    "label",
    "name",
)
OnUnmatched = Literal["warn", "error", "skip"]
_SEPARATORS = (os.sep, os.altsep or os.sep)


def get_path(row: Mapping[str, Any], path: str) -> Any:
    """Read a dotted path such as ``item.name``. Returns ``None`` if any part is missing."""
    if path in row:
        return row[path]
    value: Any = row
    for part in path.split("."):
        if not isinstance(value, Mapping) or part not in value:
            return None
        value = value[part]
    return value


def _has_path(row: Mapping[str, Any], path: str) -> bool:
    if path in row:
        return True
    value: Any = row
    for part in path.split("."):
        if not isinstance(value, Mapping) or part not in value:
            return False
        value = value[part]
    return True


def _key_value(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        return json.dumps(value, sort_keys=True)
    return str(value).strip()


class Row(dict[str, Any]):
    """A row from :func:`read_rows`: a plain dict that also knows its line in the file.

    It compares equal to a dict with the same items, and copies made with
    ``dict(row)`` or ``row.copy()`` are plain dicts.

    Attributes:
        line: The line the row starts on in the file, counting from 1 as a
            text editor does, for CSV, TSV and JSON Lines. ``None`` for JSON.
    """

    def __init__(self, data: Mapping[str, Any] | None = None, line: int | None = None) -> None:
        super().__init__(data or {})
        self.line = line


def _record(header: list[str], cells: list[str]) -> dict[Any, Any]:
    """Pair cells with column names as ``csv.DictReader`` does.

    Missing cells are ``None``; cells beyond the header go in a list under
    the key ``None``.
    """
    record: dict[Any, Any] = dict(zip(header, cells))
    if len(cells) > len(header):
        record[None] = cells[len(header) :]
    for name in header[len(cells) :]:
        record[name] = None
    return record


def _read_table(path: Path) -> tuple[list[str], list[Row]]:
    """The header and rows of a CSV or TSV file.

    Lines that are blank, or hold only empty cells (``,,,``, which
    spreadsheets often leave behind), are skipped. Each row records the line
    it starts on, which stays right when a quoted cell spans several lines.
    """
    delimiter = "\t" if path.suffix.lower() in (".tsv", ".tab") else ","
    header: list[str] | None = None
    records: list[Row] = []
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.reader(handle, delimiter=delimiter)
        end = 0
        for cells in reader:
            start, end = end + 1, reader.line_num
            if not any(cell.strip() for cell in cells):
                continue
            if header is None:
                header = cells
            else:
                records.append(Row(_record(header, cells), line=start))
    return header or [], records


def filter_rows(
    rows: Sequence[Mapping[str, Any]],
    match: str | Path | Sequence[Mapping[str, Any]],
    *,
    columns: Sequence[str] | None = None,
    on_unmatched: OnUnmatched = "warn",
) -> list[dict[str, Any]]:
    """Keep the rows that match a CSV/TSV file or a list of dicts.

    Args:
        rows: The rows to filter, e.g. from :meth:`T3Client.collect`.
        match: A CSV or TSV path (blank lines, and lines whose cells are
            all empty, are skipped), or a list of dicts.
        columns: Columns to compare. Defaults to every column of the match
            file. Dotted paths such as ``item.name`` reach into nested rows.
        on_unmatched: What to do when a match line finds no row: ``"warn"``,
            ``"error"`` (raise ValueError) or ``"skip"``.

    Values compare as stripped strings. Results follow the order of ``match``.
    """
    if on_unmatched not in ("warn", "error", "skip"):
        raise ValueError('on_unmatched must be "warn", "error" or "skip".')
    records: Sequence[Mapping[str, Any]]
    if isinstance(match, (str, Path)):
        header, records = _read_table(Path(match))
    else:
        records = [dict(m) for m in match]
        header = list(records[0]) if records else []
    keys = list(columns or header)
    if not keys:
        raise ValueError("No columns to match on.")
    if not records:
        return []

    missing = [c for c in keys if not any(_has_path(r, c) for r in rows)]
    if missing and rows:
        available = sorted({k for r in rows for k in r})
        raise ValueError(
            f"Column(s) {', '.join(missing)} aren't in the rows. Available: {', '.join(available[:30])}"
        )

    index: dict[tuple[str, ...], list[Mapping[str, Any]]] = {}
    for row in rows:
        index.setdefault(tuple(_key_value(get_path(row, c)) for c in keys), []).append(row)

    matched: list[dict[str, Any]] = []
    taken: set[int] = set()
    unmatched: list[tuple[str, ...]] = []
    for record in records:
        key = tuple(_key_value(get_path(record, c)) for c in keys)
        found = index.get(key)
        if not found:
            unmatched.append(key)
            continue
        for row in found:
            if id(row) not in taken:
                taken.add(id(row))
                matched.append(dict(row))

    if unmatched and on_unmatched != "skip":
        shown = "; ".join(", ".join(k) for k in unmatched[:10])
        more = f" (and {len(unmatched) - 10} more)" if len(unmatched) > 10 else ""
        message = f"{len(unmatched)} of {len(records)} match line(s) found no row: {shown}{more}"
        if on_unmatched == "error":
            raise ValueError(message)
        logger.warning("%s", message)
    return matched


# --------------------------------------------------------------------------- export


def flatten(row: Mapping[str, Any], prefix: str = "") -> dict[str, Any]:
    """Nested objects become dotted keys; lists become JSON text."""
    flat: dict[str, Any] = {}
    for key, value in row.items():
        name = f"{prefix}{key}"
        if isinstance(value, Mapping):
            if value:
                flat.update(flatten(value, f"{name}."))
            else:
                flat[name] = ""
        elif isinstance(value, (list, tuple)):
            flat[name] = json.dumps(value, ensure_ascii=False, default=str)
        elif value is None:
            flat[name] = ""
        else:
            flat[name] = value
    return flat


def ordered_columns(rows: Iterable[Mapping[str, Any]]) -> list[str]:
    """1.x's priority fields first, then every other column alphabetically."""
    seen: set[str] = set()
    for row in rows:
        seen.update(row)
    first = [c for c in PRIORITY_FIELDS if c in seen]
    return first + sorted(seen - set(first))


def _distinct(rows: Sequence[Any], field: str) -> list[str]:
    """The different non-empty values of ``field`` across the rows, in first-seen order."""
    values = (row.get(field) for row in rows if isinstance(row, Mapping))
    return list(dict.fromkeys(str(v) for v in values if v not in (None, "")))


def default_path(rows: Sequence[Mapping[str, Any]], extension: str, name: str | None = None) -> Path:
    """``<name>__<license>__<timestamp>.<ext>`` in the current folder.

    ``name`` defaults to the rows' ``dataModel`` when they share one, else
    ``rows``. The license part is the rows' ``licenseNumber`` when they share
    one, ``multiple`` when they hold several, and is left out when none has one.
    """
    if name is None:
        models = _distinct(rows, "dataModel")
        name = models[0] if len(models) == 1 else "rows"
    parts = [name]
    licenses = _distinct(rows, "licenseNumber")
    if licenses:
        parts.append(licenses[0] if len(licenses) == 1 else "multiple")
    parts.append(datetime.now().strftime("%Y-%m-%dT%H-%M-%S"))
    safe = ["".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in p) for p in parts]
    return Path("__".join(safe) + f".{extension}")


def _target(
    path: str | Path | None, rows: Sequence[Mapping[str, Any]], extension: str, name: str | None
) -> Path:
    """``path``; or the default file name, in ``path`` when it's a folder.

    ``name`` only shapes the default file name, so a file path ignores it.
    """
    if name is not None and not name.strip():
        raise ValueError("name= is empty.")
    if path is None:
        return default_path(rows, extension, name)
    text = os.fspath(path)
    if text.endswith(_SEPARATORS) or Path(text).is_dir():
        return Path(text) / default_path(rows, extension, name)
    return Path(text)


def to_csv(
    rows: Sequence[Mapping[str, Any]],
    path: str | Path | None = None,
    *,
    columns: Sequence[str] | None = None,
    strip_empty: bool = False,
    name: str | None = None,
) -> Path:
    """Write rows to CSV (UTF-8 with a BOM, so Excel opens it cleanly). Returns the path.

    Nested objects become dotted columns (``item.name``); lists are written as
    JSON text. ``columns`` picks and orders columns; ``strip_empty`` drops
    columns that are empty in every row.

    Without ``path``, the file is ``<dataModel>__<license>__<timestamp>.csv``
    in the current folder. A ``path`` that is an existing folder, or ends with
    ``/``, gets that default name inside it (``to_csv(rows, "output/")``).
    Missing folders are created.

    In the default name, the data model is used when every row shares one
    (otherwise ``rows``), and the license when every row shares one
    (``multiple`` when the rows hold several; left out when none has one).
    ``name=`` replaces the data-model part of the default file name
    (``name="licenses"`` gives ``licenses__<license>__<timestamp>.csv``); it
    has no effect when ``path`` is a file, so a script can pass its
    ``--output`` value through whether that's a folder or a file.

    Raises:
        ValueError: an empty ``name``.
    """
    flat = [flatten(r) for r in rows]
    fields = list(columns) if columns else ordered_columns(flat)
    if strip_empty:
        fields = [f for f in fields if any(r.get(f) not in (None, "") for r in flat)]
    target = _target(path, rows, "csv", name)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(flat)
    return target


def to_json(
    rows: Sequence[Mapping[str, Any]] | Mapping[str, Any],
    path: str | Path | None = None,
    *,
    lines: bool = False,
    name: str | None = None,
) -> Path:
    """Write rows as indented JSON, or one object per line with ``lines=True``.

    ``path`` and ``name`` work as in :func:`to_csv`: leave ``path`` out, or
    pass a folder, for a ``<dataModel>__<license>__<timestamp>.json`` (or
    ``.jsonl``) file name. ``name=`` replaces the data-model part of that
    default name; it has no effect when ``path`` is a file.

    Raises:
        ValueError: an empty ``name``.
    """
    data = list(rows) if not isinstance(rows, Mapping) else rows
    sample = data if isinstance(data, list) else [data]
    target = _target(path, sample, "jsonl" if lines else "json", name)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("w", encoding="utf-8") as handle:
        if lines:
            for row in sample:
                handle.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
        else:
            json.dump(data, handle, indent=2, ensure_ascii=False, default=str)
            handle.write("\n")
    return target


def _as_row(value: Any, line: int | None = None) -> Row:
    return Row(value if isinstance(value, dict) else {"value": value}, line=line)


def read_rows(path: str | Path) -> list[Row]:
    """Read rows back from a JSON, JSON Lines, CSV or TSV file.

    Each row is a :class:`Row`, a dict whose ``line`` attribute is the line it
    starts on in the file (``None`` for JSON), for error messages such as
    ``f"line {row.line}: ..."``.

    CSV and TSV values are strings. Blank lines, and lines whose cells are
    all empty, are skipped. A value that isn't an object (in JSON or JSON
    Lines) becomes ``{"value": ...}``.
    """
    source = Path(path)
    suffix = source.suffix.lower()
    if suffix in (".csv", ".tsv", ".tab"):
        return _read_table(source)[1]
    text = source.read_text(encoding="utf-8-sig")
    if suffix == ".jsonl":
        # Split on newlines only: str.splitlines() also breaks on characters
        # such as U+2028 that JSON allows unescaped inside strings.
        return [
            _as_row(json.loads(line), number)
            for number, line in enumerate(text.split("\n"), start=1)
            if line.strip()
        ]
    data = json.loads(text)
    if isinstance(data, dict):
        inner = data.get("data")
        return [_as_row(r) for r in inner] if isinstance(inner, list) else [_as_row(data)]
    if isinstance(data, list):
        return [_as_row(r) for r in data]
    return [_as_row(data)]
