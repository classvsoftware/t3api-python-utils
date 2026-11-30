"""local.py: filter_rows, flatten, to_csv, to_json, read_rows."""

from __future__ import annotations

import copy
import csv
import json
import os
import logging
import pickle
import re
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

import t3api_utils as t3
from t3api_utils import local
from t3api_utils.local import (
    Row,
    filter_rows,
    flatten,
    get_path,
    ordered_columns,
    read_rows,
    to_csv,
    to_json,
)

ROWS: list[dict[str, Any]] = [
    {"id": 1, "label": "PKG-A", "item": {"name": "Blue Dream", "category": "Flower"}, "qty": 10},
    {"id": 2, "label": "PKG-B", "item": {"name": "OG Kush", "category": "Flower"}, "qty": 0},
    {"id": 3, "label": "PKG-C", "item": {"name": "Gummies", "category": "Edible"}, "qty": 5},
    {"id": 4, "label": "PKG-D", "item": {"name": "Blue Dream", "category": "Flower"}, "qty": 7},
]


def write(path: Path, text: str) -> Path:
    path.write_text(text, encoding="utf-8")
    return path


# --------------------------------------------------------------------------- get_path


def test_get_path() -> None:
    row = {"a": {"b": {"c": 1}}, "x.y": "literal", "s": "str"}
    assert get_path(row, "a.b.c") == 1
    assert get_path(row, "a.b") == {"c": 1}
    assert get_path(row, "x.y") == "literal"  # a literal dotted key wins
    assert get_path(row, "a.missing") is None
    assert get_path(row, "s.deeper") is None
    assert get_path(row, "nope") is None


# --------------------------------------------------------------------------- filter_rows


def test_filter_by_csv(tmp_path: Path) -> None:
    match = write(tmp_path / "m.csv", "label\nPKG-C\nPKG-A\n")
    result = filter_rows(ROWS, match)
    # Results follow the order of the match file, not of the rows.
    assert [r["id"] for r in result] == [3, 1]
    # Copies, not the original dicts.
    assert result[1] == ROWS[0] and result[1] is not ROWS[0]


def test_filter_by_csv_path_string_with_bom(tmp_path: Path) -> None:
    match = tmp_path / "bom.csv"
    match.write_bytes("﻿label\r\nPKG-B\r\n".encode())
    assert [r["id"] for r in filter_rows(ROWS, str(match))] == [2]


@pytest.mark.parametrize("suffix", [".tsv", ".TAB"])
def test_filter_by_tsv(tmp_path: Path, suffix: str) -> None:
    match = write(tmp_path / f"m{suffix}", "label\tqty\nPKG-D\t7\nPKG-B\t0\n")
    assert [r["id"] for r in filter_rows(ROWS, match)] == [4, 2]


def test_filter_by_list_of_dicts() -> None:
    assert [r["id"] for r in filter_rows(ROWS, [{"id": 4}, {"id": 2}])] == [4, 2]


def test_filter_values_compare_as_stripped_strings(tmp_path: Path) -> None:
    match = write(tmp_path / "m.csv", "id,label\n  3 , PKG-C \n")
    assert [r["id"] for r in filter_rows(ROWS, match)] == [3]


def test_filter_dotted_columns(tmp_path: Path) -> None:
    match = write(tmp_path / "m.csv", "item.name\nGummies\nBlue Dream\n")
    # Several rows share a key: all of them come back, in row order within the key.
    assert [r["id"] for r in filter_rows(ROWS, match)] == [3, 1, 4]


def test_filter_columns_argument_restricts_comparison(tmp_path: Path) -> None:
    match = write(tmp_path / "m.csv", "label,note\nPKG-A,ignored column\n")
    assert [r["id"] for r in filter_rows(ROWS, match, columns=["label"])] == [1]


def test_filter_no_duplicate_rows(tmp_path: Path) -> None:
    match = write(tmp_path / "m.csv", "item.name\nBlue Dream\nBlue Dream\nBlue Dream\n")
    assert [r["id"] for r in filter_rows(ROWS, match)] == [1, 4]


def test_filter_key_value_types() -> None:
    rows = [
        {"id": 1, "flag": True, "tags": ["b", "a"], "meta": {"z": 1, "a": 2}, "none": None},
        {"id": 2, "flag": False, "tags": [], "meta": {}, "none": "x"},
    ]
    assert [r["id"] for r in filter_rows(rows, [{"flag": "true"}])] == [1]
    assert [r["id"] for r in filter_rows(rows, [{"flag": "false"}])] == [2]
    assert [r["id"] for r in filter_rows(rows, [{"tags": '["b", "a"]'}])] == [1]
    assert [r["id"] for r in filter_rows(rows, [{"meta": '{"a": 2, "z": 1}'}])] == [1]
    assert [r["id"] for r in filter_rows(rows, [{"none": ""}])] == [1]
    assert [r["id"] for r in filter_rows(rows, [{"none": None}])] == [1]


def test_filter_missing_column_raises(tmp_path: Path) -> None:
    match = write(tmp_path / "m.csv", "label,colour\nPKG-A,red\n")
    with pytest.raises(ValueError, match=r"Column\(s\) colour aren't in the rows\. Available: id, item, label, qty"):
        filter_rows(ROWS, match)


def test_filter_missing_dotted_column_raises() -> None:
    with pytest.raises(ValueError, match="item.colour"):
        filter_rows(ROWS, [{"item.colour": "red"}])
    with pytest.raises(ValueError, match="label.deeper"):
        filter_rows(ROWS, [{"label.deeper": "x"}])


def test_filter_column_present_in_some_rows_is_fine() -> None:
    rows: list[dict[str, Any]] = [{"id": 1}, {"id": 2, "extra": "yes"}]
    assert filter_rows(rows, [{"extra": "yes"}]) == [{"id": 2, "extra": "yes"}]


def test_filter_on_unmatched_warn(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="t3api_utils"):
        result = filter_rows(ROWS, [{"label": "PKG-A"}, {"label": "NOPE"}])
    assert [r["id"] for r in result] == [1]
    assert caplog.records[0].getMessage() == "1 of 2 match line(s) found no row: NOPE"


def test_filter_on_unmatched_error() -> None:
    with pytest.raises(ValueError, match="1 of 2 match line"):
        filter_rows(ROWS, [{"label": "PKG-A"}, {"label": "NOPE"}], on_unmatched="error")


def test_filter_on_unmatched_skip(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.DEBUG, logger="t3api_utils"):
        result = filter_rows(ROWS, [{"label": "NOPE"}, {"label": "PKG-B"}], on_unmatched="skip")
    assert [r["id"] for r in result] == [2]
    assert caplog.records == []


def test_filter_unmatched_message_is_capped() -> None:
    match = [{"label": f"MISSING-{i:02d}", "qty": "1"} for i in range(13)]
    with pytest.raises(ValueError) as info:
        filter_rows(ROWS, match, on_unmatched="error")
    message = str(info.value)
    assert message.startswith("13 of 13 match line(s) found no row: MISSING-00, 1; MISSING-01, 1;")
    assert "MISSING-09" in message and "MISSING-10" not in message
    assert message.endswith("(and 3 more)")


def test_filter_invalid_on_unmatched() -> None:
    with pytest.raises(ValueError, match="on_unmatched"):
        filter_rows(ROWS, [{"id": 1}], on_unmatched="ignore")  # type: ignore[arg-type]


def test_filter_no_columns() -> None:
    with pytest.raises(ValueError, match="No columns"):
        filter_rows(ROWS, [])
    with pytest.raises(ValueError, match="No columns"):
        filter_rows(ROWS, [{}])


def test_filter_empty_file(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="No columns"):
        filter_rows(ROWS, write(tmp_path / "empty.csv", ""))


def test_filter_header_only_file_returns_nothing(tmp_path: Path) -> None:
    assert filter_rows(ROWS, write(tmp_path / "h.csv", "label\n")) == []


def test_filter_empty_match_list_with_columns() -> None:
    assert filter_rows(ROWS, [], columns=["label"]) == []


def test_filter_no_rows_warns_about_every_line(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.WARNING, logger="t3api_utils"):
        assert filter_rows([], [{"label": "PKG-A"}]) == []
    assert "1 of 1 match line(s) found no row" in caplog.text


# --------------------------------------------------------------------------- flatten / columns


def test_flatten() -> None:
    row = {
        "id": 1,
        "item": {"name": "Blue Dream", "strain": {"name": "BD", "thc": 0.2}},
        "empty": {},
        "tags": ["a", "ü"],
        "pair": (1, 2),
        "when": [datetime(2026, 1, 2, 3, 4, 5)],
        "none": None,
        "flag": False,
        "zero": 0,
    }
    assert flatten(row) == {
        "id": 1,
        "item.name": "Blue Dream",
        "item.strain.name": "BD",
        "item.strain.thc": 0.2,
        "empty": "",
        "tags": '["a", "ü"]',
        "pair": "[1, 2]",
        "when": '["2026-01-02 03:04:05"]',
        "none": "",
        "flag": False,
        "zero": 0,
    }
    assert flatten({"a": 1}, prefix="p.") == {"p.a": 1}


def test_ordered_columns() -> None:
    rows = [{"zeta": 1, "name": "n", "id": 1}, {"alpha": 2, "licenseNumber": "L", "hostname": "h"}]
    assert ordered_columns(rows) == ["hostname", "licenseNumber", "id", "name", "alpha", "zeta"]
    assert ordered_columns([]) == []


def test_default_path() -> None:
    stamp = r"\d{4}-\d{2}-\d{2}T\d{2}-\d{2}-\d{2}"
    path = local.default_path([{"dataModel": "ACTIVE_PACKAGE", "licenseNumber": "LIC-1"}], "csv")
    assert re.fullmatch(rf"ACTIVE_PACKAGE__LIC-1__{stamp}\.csv", str(path))
    assert re.fullmatch(rf"rows__{stamp}\.json", str(local.default_path([], "json")))
    unsafe = local.default_path([{"dataModel": "a/b c", "licenseNumber": "x:y"}], "csv")
    assert re.fullmatch(rf"a_b_c__x_y__{stamp}\.csv", str(unsafe))


# --------------------------------------------------------------------------- to_csv


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        return list(csv.DictReader(handle))


def test_to_csv_writes_bom_dotted_columns_and_json_lists(tmp_path: Path) -> None:
    rows = [
        {"name": "Blue Dream", "id": 1, "item": {"category": "Flower"}, "tags": ["a", "b"], "note": None},
        {"id": 2, "name": "Gummies", "extra": "only here"},
    ]
    target = to_csv(rows, tmp_path / "out.csv")
    assert target == tmp_path / "out.csv"
    raw = target.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    header = raw[3:].split(b"\r\n", 1)[0].decode()
    assert header == "id,name,extra,item.category,note,tags"
    assert read_csv(target) == [
        {"id": "1", "name": "Blue Dream", "extra": "", "item.category": "Flower", "note": "", "tags": '["a", "b"]'},
        {"id": "2", "name": "Gummies", "extra": "only here", "item.category": "", "note": "", "tags": ""},
    ]


def test_to_csv_strip_empty(tmp_path: Path) -> None:
    rows = [{"id": 1, "blank": "", "none": None, "half": ""}, {"id": 2, "blank": "", "half": "x"}]
    target = to_csv(rows, tmp_path / "s.csv", strip_empty=True)
    assert list(read_csv(target)[0]) == ["id", "half"]


def test_to_csv_columns_pick_and_order(tmp_path: Path) -> None:
    target = to_csv(ROWS, tmp_path / "c.csv", columns=["item.name", "id"])
    assert read_csv(target)[0] == {"item.name": "Blue Dream", "id": "1"}


def test_to_csv_default_name_in_current_folder(isolated: Path) -> None:
    target = to_csv([{"dataModel": "ITEM", "licenseNumber": "LIC-9", "id": 1}])
    assert not target.is_absolute()
    assert target.name.startswith("ITEM__LIC-9__") and target.suffix == ".csv"
    assert (isolated / "work" / target).exists()


def test_to_csv_creates_parent_folders(tmp_path: Path) -> None:
    target = to_csv([{"id": 1}], str(tmp_path / "a" / "b" / "x.csv"))
    assert target.exists()


def test_to_csv_empty_rows(tmp_path: Path) -> None:
    target = to_csv([], tmp_path / "e.csv")
    assert target.read_bytes() == b"\xef\xbb\xbf\r\n"


def test_to_csv_round_trip(tmp_path: Path) -> None:
    target = to_csv(ROWS, tmp_path / "rt.csv")
    back = read_rows(target)
    assert [r["label"] for r in back] == ["PKG-A", "PKG-B", "PKG-C", "PKG-D"]
    assert back[0]["item.name"] == "Blue Dream"
    assert back[1]["qty"] == "0"


# --------------------------------------------------------------------------- to_json


def test_to_json_indented(tmp_path: Path) -> None:
    rows = [{"id": 1, "name": "ü", "when": datetime(2026, 1, 2)}]
    target = to_json(rows, tmp_path / "o.json")
    text = target.read_text(encoding="utf-8")
    assert text == '[\n  {\n    "id": 1,\n    "name": "ü",\n    "when": "2026-01-02 00:00:00"\n  }\n]\n'


def test_to_json_lines(tmp_path: Path) -> None:
    target = to_json([{"id": 1}, {"id": 2, "n": "ü"}], tmp_path / "o.jsonl", lines=True)
    assert target.read_text(encoding="utf-8") == '{"id": 1}\n{"id": 2, "n": "ü"}\n'


def test_to_json_mapping(tmp_path: Path) -> None:
    target = to_json({"data": [{"id": 1}], "total": 1}, tmp_path / "m.json")
    assert json.loads(target.read_text(encoding="utf-8")) == {"data": [{"id": 1}], "total": 1}
    lines = to_json({"id": 7}, tmp_path / "m.jsonl", lines=True)
    assert lines.read_text(encoding="utf-8") == '{"id": 7}\n'


def test_to_json_default_names(isolated: Path) -> None:
    plain = to_json([{"dataModel": "ITEM", "id": 1}])
    assert plain.name.startswith("ITEM__") and plain.suffix == ".json"
    jsonl = to_json([{"id": 1}], lines=True)
    assert jsonl.name.startswith("rows__") and jsonl.suffix == ".jsonl"
    mapping = to_json({"dataModel": "WHOAMI", "licenseNumber": "L"})
    assert mapping.name.startswith("WHOAMI__L__")
    assert (isolated / "work" / plain).exists()


# --------------------------------------------------------------------------- read_rows


def test_read_rows_csv_and_tsv(tmp_path: Path) -> None:
    assert read_rows(write(tmp_path / "a.csv", "x,y\n1,2\n")) == [{"x": "1", "y": "2"}]
    assert read_rows(write(tmp_path / "a.tsv", "x\ty\n1\t2\n")) == [{"x": "1", "y": "2"}]
    assert read_rows(str(write(tmp_path / "a.tab", "x\n3\n"))) == [{"x": "3"}]


def test_read_rows_jsonl_skips_blank_lines(tmp_path: Path) -> None:
    path = write(tmp_path / "a.jsonl", '{"a": 1}\n\n   \n{"a": 2}\n')
    assert read_rows(path) == [{"a": 1}, {"a": 2}]


def test_read_rows_json_list(tmp_path: Path) -> None:
    assert read_rows(write(tmp_path / "a.json", '[{"a": 1}, 2, "s"]')) == [{"a": 1}, {"value": 2}, {"value": "s"}]


def test_read_rows_wrapped_data(tmp_path: Path) -> None:
    path = write(tmp_path / "page.json", '{"page": 1, "data": [{"id": 1}, {"id": 2}]}')
    assert read_rows(path) == [{"id": 1}, {"id": 2}]


def test_read_rows_single_object(tmp_path: Path) -> None:
    assert read_rows(write(tmp_path / "o.json", '{"id": 1, "data": "not a list"}')) == [
        {"id": 1, "data": "not a list"}
    ]
    assert read_rows(write(tmp_path / "w.json", '{"id": 2}')) == [{"id": 2}]


def test_read_rows_scalar(tmp_path: Path) -> None:
    assert read_rows(write(tmp_path / "s.json", "42")) == [{"value": 42}]


def test_read_rows_json_with_bom_and_unknown_extension(tmp_path: Path) -> None:
    path = tmp_path / "data.txt"
    path.write_bytes('﻿[{"a": "ü"}]'.encode())
    assert read_rows(path) == [{"a": "ü"}]


def test_read_rows_round_trip_json(tmp_path: Path) -> None:
    assert read_rows(to_json(ROWS, tmp_path / "r.json")) == ROWS
    assert read_rows(to_json(ROWS, tmp_path / "r.jsonl", lines=True)) == ROWS


# --------------------------------------------------------------------------- folders as paths

ITEM_ROWS = [{"dataModel": "ITEM", "licenseNumber": "LIC-9", "id": 1}]


def test_to_csv_into_an_existing_folder(tmp_path: Path) -> None:
    folder = tmp_path / "output"
    folder.mkdir()
    for path in (folder, str(folder)):
        target = to_csv(ITEM_ROWS, path)
        assert target.parent == folder
        assert target.name.startswith("ITEM__LIC-9__") and target.suffix == ".csv"
        assert read_csv(target) == [{"dataModel": "ITEM", "licenseNumber": "LIC-9", "id": "1"}]


def test_to_csv_trailing_slash_creates_the_folder(isolated: Path) -> None:
    target = to_csv(ITEM_ROWS, "output/")
    assert target.parent == Path("output")
    assert target.name.startswith("ITEM__LIC-9__")
    assert (isolated / "work" / target).is_file()


def test_to_csv_os_separator_counts_as_a_folder(isolated: Path) -> None:
    target = to_csv(ITEM_ROWS, "exports" + os.sep)
    assert target.parent == Path("exports")


def test_to_json_into_a_folder(tmp_path: Path) -> None:
    folder = tmp_path / "out"
    folder.mkdir()
    plain = to_json(ITEM_ROWS, folder)
    lines = to_json(ITEM_ROWS, f"{folder}/nested/", lines=True)
    mapping = to_json({"dataModel": "WHOAMI"}, folder)
    assert plain.parent == folder and plain.suffix == ".json"
    assert lines.parent == folder / "nested" and lines.suffix == ".jsonl"
    assert mapping.name.startswith("WHOAMI__")
    assert json.loads(plain.read_text(encoding="utf-8")) == ITEM_ROWS


def test_a_file_path_without_a_slash_is_still_a_file(tmp_path: Path) -> None:
    target = to_csv(ITEM_ROWS, tmp_path / "new-name")
    assert target == tmp_path / "new-name" and target.is_file()


# --------------------------------------------------------------------------- default names and name=

STAMP = r"\d{4}-\d{2}-\d{2}T\d{2}-\d{2}-\d{2}"


def test_default_name_uses_a_license_only_when_every_row_shares_it() -> None:
    one = [{"dataModel": "ITEM", "licenseNumber": "LIC-1"}, {"dataModel": "ITEM", "licenseNumber": "LIC-1"}]
    assert re.fullmatch(rf"ITEM__LIC-1__{STAMP}\.csv", str(local.default_path(one, "csv")))
    several = [{"dataModel": "ITEM", "licenseNumber": "LIC-1"}, {"dataModel": "ITEM", "licenseNumber": "LIC-2"}]
    assert re.fullmatch(rf"ITEM__multiple__{STAMP}\.csv", str(local.default_path(several, "csv")))
    # Rows without a license don't count against the one the others share.
    partly: list[dict[str, Any]] = [{"licenseNumber": "LIC-1"}, {"licenseNumber": ""}, {"id": 3}]
    assert re.fullmatch(rf"rows__LIC-1__{STAMP}\.csv", str(local.default_path(partly, "csv")))


def test_default_name_uses_a_data_model_only_when_every_row_shares_it() -> None:
    mixed = [{"dataModel": "ITEM"}, {"dataModel": "PACKAGE"}]
    assert re.fullmatch(rf"rows__{STAMP}\.json", str(local.default_path(mixed, "json")))


def test_default_name_ignores_rows_that_are_not_objects() -> None:
    values: Any = ["a", 1]
    assert re.fullmatch(rf"rows__{STAMP}\.json", str(local.default_path(values, "json")))
    assert to_json(values, "out/").name.startswith("rows__")


def test_name_replaces_the_data_model(isolated: Path) -> None:
    licenses = [{"licenseNumber": "LIC-1", "licenseName": "One"}, {"licenseNumber": "LIC-2", "licenseName": "Two"}]
    target = to_csv(licenses, "output/", name="licenses")
    assert target.parent == Path("output")
    assert re.fullmatch(rf"licenses__multiple__{STAMP}\.csv", target.name)
    in_cwd = to_csv(ITEM_ROWS, name="items export")
    assert re.fullmatch(rf"items_export__LIC-9__{STAMP}\.csv", str(in_cwd))
    hits = to_json([{"score": 1}], "output/", name="search", lines=True)
    assert re.fullmatch(rf"search__{STAMP}\.jsonl", hits.name)


def test_name_is_ignored_with_a_file_path(tmp_path: Path) -> None:
    # Scripts pass their --output value through, folder or file.
    target = to_csv(ITEM_ROWS, tmp_path / "chosen.csv", name="items")
    assert target == tmp_path / "chosen.csv"
    assert to_json(ITEM_ROWS, tmp_path / "chosen.json", name="items") == tmp_path / "chosen.json"


@pytest.mark.parametrize("name", ["", "   "])
def test_an_empty_name_raises(tmp_path: Path, name: str) -> None:
    with pytest.raises(ValueError, match="name= is empty"):
        to_csv(ITEM_ROWS, "output/", name=name)
    with pytest.raises(ValueError, match="name= is empty"):
        to_json(ITEM_ROWS, tmp_path / "file.json", name=name)


# --------------------------------------------------------------------------- Row and line numbers


def test_rows_from_a_csv_know_their_lines(tmp_path: Path) -> None:
    text = (
        "label,note\n"  # 1
        "PKG-A,plain\n"  # 2
        "\n"  # 3 (blank)
        'PKG-B,"two\n'  # 4
        'lines"\n'  # 5
        ",,\n"  # 6 (only empty cells)
        " , \n"  # 7 (only blanks)
        "PKG-C,last\n"  # 8
    )
    path = tmp_path / "in.csv"
    path.write_bytes(text.encode())  # bytes, so Windows doesn't turn the quoted cell's \n into \r\n
    rows = read_rows(path)
    assert rows == [
        {"label": "PKG-A", "note": "plain"},
        {"label": "PKG-B", "note": "two\nlines"},
        {"label": "PKG-C", "note": "last"},
    ]
    assert [r.line for r in rows] == [2, 4, 8]
    assert all(isinstance(r, Row) and isinstance(r, dict) for r in rows)


def test_a_header_after_blank_lines(tmp_path: Path) -> None:
    rows = read_rows(write(tmp_path / "in.tsv", "\n\nlabel\tqty\nA\t1\n"))
    assert rows == [{"label": "A", "qty": "1"}]
    assert rows[0].line == 4


def test_short_and_long_csv_rows_match_dictreader(tmp_path: Path) -> None:
    path = write(tmp_path / "in.csv", "a,b,c\n1\n1,2,3,4,5\n")
    with path.open(newline="", encoding="utf-8-sig") as handle:
        expected = [dict(r) for r in csv.DictReader(handle)]
    assert read_rows(path) == expected == [{"a": "1", "b": None, "c": None}, {"a": "1", "b": "2", "c": "3", None: ["4", "5"]}]


def test_empty_csv_files(tmp_path: Path) -> None:
    assert read_rows(write(tmp_path / "empty.csv", "")) == []
    assert read_rows(write(tmp_path / "blank.csv", "\n,,\n")) == []
    assert read_rows(write(tmp_path / "header.csv", "a,b\n")) == []


def test_crlf_line_endings_count_once(tmp_path: Path) -> None:
    path = tmp_path / "in.csv"
    path.write_bytes(b"a\r\n1\r\n\r\n2\r\n")
    assert [r.line for r in read_rows(path)] == [2, 4]


def test_jsonl_rows_know_their_lines(tmp_path: Path) -> None:
    rows = read_rows(write(tmp_path / "a.jsonl", '{"a": 1}\n\n{"a": 2}\n[1, 2]\n'))
    assert rows == [{"a": 1}, {"a": 2}, {"value": [1, 2]}]
    assert [r.line for r in rows] == [1, 3, 4]


def test_jsonl_round_trip_with_unicode_line_separators(tmp_path: Path) -> None:
    rows = [{"note": "a b"}, {"note": "c\x85d"}, {"note": "e f"}]
    back = read_rows(to_json(rows, tmp_path / "r.jsonl", lines=True))
    assert back == rows
    assert [r.line for r in back] == [1, 2, 3]


def test_json_rows_have_no_line(tmp_path: Path) -> None:
    rows = read_rows(write(tmp_path / "a.json", '{"data": [{"a": 1}, 2]}'))
    assert rows == [{"a": 1}, {"value": 2}]
    assert [r.line for r in rows] == [None, None]


def test_row_is_a_dict() -> None:
    row = Row({"a": 1}, line=7)
    assert row == {"a": 1}
    assert row.line == 7
    assert Row().line is None and Row() == {}
    assert type(dict(row)) is dict and type(row.copy()) is dict
    assert json.dumps(row) == '{"a": 1}'
    copied = copy.copy(row)
    assert copied == row and copied.line == 7
    assert pickle.loads(pickle.dumps(row)).line == 7


def test_filter_rows_skips_empty_lines_in_the_match_file(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    path = write(tmp_path / "m.csv", "label\nPKG-A\n,\n\nPKG-C\n")
    with caplog.at_level(logging.WARNING, logger="t3api_utils"):
        assert [r["id"] for r in filter_rows(ROWS, path)] == [1, 3]
    assert "found no row" not in caplog.text


def test_flatten_is_exported() -> None:
    assert t3.flatten is local.flatten
    assert t3.Row is local.Row
    assert {"flatten", "Row"} <= set(t3.__all__)
