"""client.smart_lists and SmartList."""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import httpx2
import pytest

from t3api_utils import _console
from t3api_utils.auth.credentials import SecretKeyAuth
from t3api_utils.client import T3Client
from t3api_utils.errors import NotFound, SmartListResolveError, SpecError
from t3api_utils.smart_lists import ENTRIES_PER_REQUEST, SmartList, normalize_entries, read_handles
from tests.conftest import Router, cursor_paginated

LIST = {"id": "tl-1", "name": "Room A", "licenseNumber": "LIC-1", "t3EndpointId": "METRC_ACTIVE_PACKAGES", "entryCount": 2}
RESOLVE = "/v2/smart-lists/{smart_list_id}/resolve"


def body_of(request: httpx2.Request) -> Any:
    return json.loads(request.content)


def resolved(
    handle: str, status: str = "FOUND", match_count: int = 1, obj: dict[str, Any] | None = None
) -> dict[str, Any]:
    """One item from /resolve: the entry's fields plus status, matchCount and object."""
    return {
        "handle": handle,
        "name": None,
        "metadata": None,
        "scannedAt": None,
        "scannedBy": None,
        "createdAt": "2026-12-01T00:00:00Z",
        "createdBy": "user-1",
        "status": status,
        "matchCount": match_count,
        "object": obj,
    }


@pytest.fixture
def bars(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """Every progress bar opened: its label, total, whether it shows, and how far it advanced."""
    opened: list[dict[str, Any]] = []

    @contextmanager
    def fake_bar(label: str, total: int | None, enabled: bool) -> Iterator[Callable[[int], None]]:
        bar: dict[str, Any] = {"label": label, "total": total, "enabled": enabled, "advanced": 0}
        opened.append(bar)

        def advance(n: int = 1) -> None:
            bar["advanced"] += n

        yield advance

    monkeypatch.setattr(_console, "progress_bar", fake_bar)
    return opened


@pytest.fixture
def lic_client(router: Router) -> Iterator[T3Client]:
    c = T3Client(
        auth=SecretKeyAuth("test-secret-key"),
        license="LIC-1",
        transport=router.transport,
        spec="bundled",
        rate_limit=None,
    )
    yield c
    c.close()


def echo_created(request: httpx2.Request) -> httpx2.Response:
    """POST /v2/smart-lists: echo the list back, wrapped in data."""
    body = body_of(request)
    data = {"id": "tl-new", **{k: v for k, v in body.items() if k != "entries"}}
    data["entryCount"] = len(body.get("entries", []))
    return httpx2.Response(201, json={"data": data})


# --------------------------------------------------------------------------- normalize_entries


def test_normalize_entries(caplog: pytest.LogCaptureFixture) -> None:
    entries: list[Any] = [
        " 1A4000000000000000000001 ",
        {"handle": "1a4000000000000000000001", "note": "repeat, other case"},
        {"handle": "1A4000000000000000000002", "metadata": {"room": "A"}},
        "",
        "   ",
        {"handle": None},
        {"metadata": {"no": "handle"}},
        "1A4000000000000000000003",
        "1A4000000000000000000003",
    ]
    with caplog.at_level(logging.INFO, logger="t3api_utils"):
        out = normalize_entries(entries)
    assert out == [
        {"handle": "1A4000000000000000000001"},
        {"handle": "1A4000000000000000000002", "metadata": {"room": "A"}},
        {"handle": "1A4000000000000000000003"},
    ]
    assert "Skipped 2 repeated handle(s)." in caplog.text


def test_normalize_entries_does_not_mutate_input_dicts() -> None:
    entry = {"handle": "  abc  "}
    assert normalize_entries([entry]) == [{"handle": "abc"}]
    assert entry == {"handle": "  abc  "}


def test_normalize_entries_without_repeats_logs_nothing(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.INFO, logger="t3api_utils"):
        assert normalize_entries(["a", "b"]) == [{"handle": "a"}, {"handle": "b"}]
    assert caplog.text == ""


# --------------------------------------------------------------------------- read_handles


def test_read_handles_csv(tmp_path: Path) -> None:
    source = tmp_path / "labels.csv"
    source.write_text("﻿label,room\n A1 ,x\n,y\n  ,z\nA2,w\n", encoding="utf-8")
    assert read_handles(source, "label") == ["A1", "A2"]


@pytest.mark.parametrize("suffix", [".tsv", ".TAB"])
def test_read_handles_tsv_by_suffix(tmp_path: Path, suffix: str) -> None:
    source = tmp_path / f"labels{suffix}"
    source.write_text("label\troom\nA1\tx, y\nA2\tz\n", encoding="utf-8")
    assert read_handles(source, "label") == ["A1", "A2"]


def test_read_handles_explicit_delimiter(tmp_path: Path) -> None:
    source = tmp_path / "labels.txt"
    source.write_text("label;room\nA1;x\n", encoding="utf-8")
    assert read_handles(str(source), "label", delimiter=";") == ["A1"]


def test_read_handles_missing_column(tmp_path: Path) -> None:
    source = tmp_path / "labels.csv"
    source.write_text("tag,room\nA1,x\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"labels.csv has no column 'label'. Columns: tag, room"):
        read_handles(source, "label")


def test_read_handles_empty_file(tmp_path: Path) -> None:
    source = tmp_path / "empty.csv"
    source.write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="has no column 'label'. Columns: $"):
        read_handles(source, "label")


# --------------------------------------------------------------------------- list / get


def test_list_reads_every_page_by_cursor(client: T3Client, router: Router) -> None:
    lists = [{"id": f"tl-{i}"} for i in range(5)]
    router.add("GET", "/v2/smart-lists", handler=cursor_paginated(lists, page_size=2))
    assert client.smart_lists.list() == lists
    assert [dict(r.url.params) for r in router.calls] == [
        {"pageSize": "500"},
        {"pageSize": "500", "cursor": "2"},
        {"pageSize": "500", "cursor": "4"},
    ]


def test_list_license_defaults_to_client_license(lic_client: T3Client, router: Router) -> None:
    router.add("GET", "/v2/smart-lists", handler=cursor_paginated([]))
    lic_client.smart_lists.list()
    lic_client.smart_lists.list(license="LIC-2")
    assert [r.url.params["licenseNumber"] for r in router.calls] == ["LIC-1", "LIC-2"]


@pytest.mark.parametrize(("archived", "expected"), [(True, "true"), (False, "false")])
def test_list_filters(client: T3Client, router: Router, archived: bool, expected: str) -> None:
    router.add("GET", "/v2/smart-lists", handler=cursor_paginated([]))
    client.smart_lists.list(
        license="LIC-1", visibility="LICENSE", endpoint="METRC_ACTIVE_PACKAGES", archived=archived
    )
    params = router.calls[0].url.params
    assert params["licenseNumber"] == "LIC-1"
    assert params["visibility"] == "LICENSE"
    assert params["t3EndpointId"] == "METRC_ACTIVE_PACKAGES"
    assert params["archived"] == expected


@pytest.mark.parametrize("payload", [{"data": LIST}, LIST], ids=["wrapped", "bare"])
def test_get(client: T3Client, router: Router, payload: dict[str, Any]) -> None:
    router.add("GET", "/v2/smart-lists/{smart_list_id}", json=payload)
    smart_list = client.smart_lists.get("tl-1")
    assert isinstance(smart_list, SmartList)
    assert smart_list.data == LIST
    assert router.calls[0].url.path == "/v2/smart-lists/tl-1"


def test_get_url_encodes_the_id(client: T3Client, router: Router) -> None:
    # The decoded path contains a slash, so route it literally.
    router.add("GET", "/v2/smart-lists/a b/c", json=LIST)
    client.smart_lists.get("a b/c")
    assert router.calls[0].url.raw_path == b"/v2/smart-lists/a%20b%2Fc"


def test_get_missing_raises(client: T3Client, router: Router) -> None:
    router.add("GET", "/v2/smart-lists/{smart_list_id}", status=404, json={"detail": "no such list"})
    with pytest.raises(NotFound):
        client.smart_lists.get("nope")


# --------------------------------------------------------------------------- create


def test_create_with_default_license(lic_client: T3Client, router: Router) -> None:
    router.add("POST", "/v2/smart-lists", handler=echo_created)
    smart_list = lic_client.smart_lists.create("Room A", handles=["A1", "a1", "A2"])
    body = body_of(router.calls[0])
    assert body == {
        "name": "Room A",
        "licenseNumber": "LIC-1",
        "visibility": "USER",
        "entries": [{"handle": "A1"}, {"handle": "A2"}],
    }
    assert smart_list.id == "tl-new"
    assert smart_list.name == "Room A"
    assert len(router.calls) == 1


def test_create_with_all_options(client: T3Client, router: Router) -> None:
    router.add("POST", "/v2/smart-lists", handler=echo_created)
    smart_list = client.smart_lists.create(
        "Room B",
        license="LIC-2",
        endpoint="METRC_ACTIVE_PACKAGES",
        visibility="LICENSE",
        handles=[{"handle": "A1", "metadata": {"room": "B"}}],
        metadata={"source": "test"},
    )
    assert body_of(router.calls[0]) == {
        "name": "Room B",
        "licenseNumber": "LIC-2",
        "visibility": "LICENSE",
        "t3EndpointId": "METRC_ACTIVE_PACKAGES",
        "metadata": {"source": "test"},
        "entries": [{"handle": "A1", "metadata": {"room": "B"}}],
    }
    assert smart_list.license == "LIC-2"
    assert smart_list.endpoint == "METRC_ACTIVE_PACKAGES"


def test_create_without_handles_sends_no_entries(lic_client: T3Client, router: Router) -> None:
    router.add("POST", "/v2/smart-lists", handler=echo_created)
    lic_client.smart_lists.create("Empty")
    assert "entries" not in body_of(router.calls[0])


def test_create_explicit_license_wins(lic_client: T3Client, router: Router) -> None:
    router.add("POST", "/v2/smart-lists", handler=echo_created)
    lic_client.smart_lists.create("X", license="LIC-OTHER")
    assert body_of(router.calls[0])["licenseNumber"] == "LIC-OTHER"


def test_create_without_license_raises(client: T3Client, router: Router) -> None:
    with pytest.raises(ValueError, match="license="):
        client.smart_lists.create("Room A")
    assert router.calls == []


def test_create_with_more_than_5000_handles(
    lic_client: T3Client, router: Router, caplog: pytest.LogCaptureFixture
) -> None:
    handles = [f"H{i:05d}" for i in range(ENTRIES_PER_REQUEST * 2 + 1)]
    added: list[int] = []

    def add_entries(request: httpx2.Request) -> httpx2.Response:
        count = len(body_of(request)["entries"])
        added.append(count)
        return httpx2.Response(200, json={"created": count, "updated": 0})

    router.add("POST", "/v2/smart-lists", handler=echo_created)
    router.add("POST", "/v2/smart-lists/{smart_list_id}/entries", handler=add_entries)
    router.add("GET", "/v2/smart-lists/{smart_list_id}", json={"data": {"id": "tl-new", "name": "Big", "entryCount": len(handles)}})
    with caplog.at_level(logging.WARNING, logger="t3api_utils"):
        smart_list = lic_client.smart_lists.create("Big", handles=handles)
    # A list has no size limit, only each request does, so there's nothing to warn about.
    assert caplog.text == ""

    create_body = body_of(router.requests("POST", "/v2/smart-lists")[0])
    assert [e["handle"] for e in create_body["entries"]] == handles[:ENTRIES_PER_REQUEST]
    assert added == [ENTRIES_PER_REQUEST, 1]
    second = body_of(router.requests("POST", "/v2/smart-lists/tl-new/entries")[0])
    assert second["entries"][0] == {"handle": handles[ENTRIES_PER_REQUEST]}
    # The list is re-read so its entry count is current.
    assert len(router.requests("GET", "/v2/smart-lists/tl-new")) == 1
    assert smart_list.data["entryCount"] == len(handles)


# --------------------------------------------------------------------------- from_rows / from_csv


def test_from_rows_with_dotted_field(lic_client: T3Client, router: Router) -> None:
    router.add("POST", "/v2/smart-lists", handler=echo_created)
    rows: list[dict[str, Any]] = [
        {"item": {"label": "A1"}},
        {"item": {"label": ""}},
        {"item": {}},
        {"other": 1},
        {"item": {"label": 12345}},
    ]
    smart_list = lic_client.smart_lists.from_rows(
        rows, "item.label", name="From rows", endpoint="METRC_ACTIVE_PACKAGES", visibility="LICENSE"
    )
    body = body_of(router.calls[0])
    assert body["entries"] == [{"handle": "A1"}, {"handle": "12345"}]
    assert body["name"] == "From rows"
    assert body["visibility"] == "LICENSE"
    assert body["t3EndpointId"] == "METRC_ACTIVE_PACKAGES"
    assert smart_list.id == "tl-new"


def test_from_csv_name_defaults_to_file_stem(lic_client: T3Client, router: Router, tmp_path: Path) -> None:
    source = tmp_path / "room_a.csv"
    source.write_text("label\nA1\nA2\n", encoding="utf-8")
    router.add("POST", "/v2/smart-lists", handler=echo_created)
    lic_client.smart_lists.from_csv(source, "label")
    body = body_of(router.calls[0])
    assert body["name"] == "room_a"
    assert body["entries"] == [{"handle": "A1"}, {"handle": "A2"}]


def test_from_csv_with_options(client: T3Client, router: Router, tmp_path: Path) -> None:
    source = tmp_path / "labels.txt"
    source.write_text("label|x\nA1|1\n", encoding="utf-8")
    router.add("POST", "/v2/smart-lists", handler=echo_created)
    client.smart_lists.from_csv(
        str(source),
        "label",
        name="Named",
        license="LIC-3",
        endpoint="METRC_ACTIVE_ITEMS",
        visibility="LICENSE",
        delimiter="|",
    )
    assert body_of(router.calls[0]) == {
        "name": "Named",
        "licenseNumber": "LIC-3",
        "visibility": "LICENSE",
        "t3EndpointId": "METRC_ACTIVE_ITEMS",
        "entries": [{"handle": "A1"}],
    }


def test_from_csv_missing_column_sends_nothing(lic_client: T3Client, router: Router, tmp_path: Path) -> None:
    source = tmp_path / "labels.csv"
    source.write_text("tag\nA1\n", encoding="utf-8")
    with pytest.raises(ValueError, match="no column 'label'"):
        lic_client.smart_lists.from_csv(source, "label")
    assert router.calls == []


# --------------------------------------------------------------------------- update / add / remove / scan


def test_update(client: T3Client, router: Router) -> None:
    router.add("PATCH", "/v2/smart-lists/{smart_list_id}", json={"data": {**LIST, "name": "Renamed"}})
    smart_list = client.smart_lists.update("tl-1", name="Renamed", archived=True)
    assert body_of(router.calls[0]) == {"name": "Renamed", "archived": True}
    assert smart_list.name == "Renamed"


def test_update_with_empty_response(client: T3Client, router: Router) -> None:
    router.add("PATCH", "/v2/smart-lists/{smart_list_id}", status=204, content=b"")
    assert client.smart_lists.update("tl-1", name="x").data == {}


def test_add_chunks_and_sums_counts(client: T3Client, router: Router) -> None:
    sizes: list[int] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        count = len(body_of(request)["entries"])
        sizes.append(count)
        return httpx2.Response(200, json={"data": {"created": count - 1, "updated": 1, "other": "x"}})

    router.add("POST", "/v2/smart-lists/{smart_list_id}/entries", handler=handler)
    entries = [f"H{i}" for i in range(ENTRIES_PER_REQUEST + 10)] + ["h0"]
    assert client.smart_lists.add("tl-1", entries) == {"created": ENTRIES_PER_REQUEST + 8, "updated": 2}
    assert sizes == [ENTRIES_PER_REQUEST, 10]


def test_add_with_missing_counts(client: T3Client, router: Router) -> None:
    router.add("POST", "/v2/smart-lists/{smart_list_id}/entries", status=204, content=b"")
    assert client.smart_lists.add("tl-1", [{"handle": "A1"}]) == {"created": 0, "updated": 0}
    router.add("POST", "/v2/smart-lists/{smart_list_id}/entries", json={"created": None})
    assert client.smart_lists.add("tl-1", ["A1"]) == {"created": 0, "updated": 0}


def test_add_nothing_sends_nothing(client: T3Client, router: Router) -> None:
    assert client.smart_lists.add("tl-1", ["", "  "]) == {"created": 0, "updated": 0}
    assert router.calls == []


def test_remove_chunks_and_merges(client: T3Client, router: Router) -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        handles = body_of(request)["handles"]
        return httpx2.Response(
            200,
            json={
                "deleted": len(handles) - 1,
                "handlesNotFound": [handles[0]],
                "complete": True,
                "listId": "tl-1",
            },
        )

    router.add("DELETE", "/v2/smart-lists/{smart_list_id}/entries", handler=handler)
    handles = [f"H{i}" for i in range(ENTRIES_PER_REQUEST * 2 + 3)]
    result = client.smart_lists.remove("tl-1", handles)
    assert result == {
        "deleted": len(handles) - 3,
        "handlesNotFound": ["H0", f"H{ENTRIES_PER_REQUEST}", f"H{ENTRIES_PER_REQUEST * 2}"],
        "complete": True,
        "listId": "tl-1",
    }
    requests = router.requests("DELETE", "/v2/smart-lists/tl-1/entries")
    assert [len(body_of(r)["handles"]) for r in requests] == [ENTRIES_PER_REQUEST, ENTRIES_PER_REQUEST, 3]


def test_scan_with_and_without_timestamp(client: T3Client, router: Router) -> None:
    router.add("POST", "/v2/smart-lists/{smart_list_id}/scan", json={"data": {"scanned": 2, "alreadyScanned": []}})
    assert client.smart_lists.scan("tl-1", ["A1", "A2", "a2"]) == {"scanned": 2, "alreadyScanned": []}
    assert body_of(router.calls[0]) == {"handles": ["A1", "A2"]}
    client.smart_lists.scan("tl-1", ["A1"], scanned_at="2026-11-23T10:00:00Z")
    assert body_of(router.calls[1]) == {"handles": ["A1"], "scannedAt": "2026-11-23T10:00:00Z"}


# --------------------------------------------------------------------------- entries / resolve


def test_entries_reads_every_page_by_cursor(client: T3Client, router: Router) -> None:
    entries = [{"handle": f"H{i}"} for i in range(5)]
    router.add("GET", "/v2/smart-lists/{smart_list_id}/entries", handler=cursor_paginated(entries, page_size=2))
    assert client.smart_lists.entries("tl-1") == entries
    assert [r.url.params.get("cursor") for r in router.calls] == [None, "2", "4"]
    assert {r.url.params["pageSize"] for r in router.calls} == {"500"}
    assert {r.url.path for r in router.calls} == {"/v2/smart-lists/tl-1/entries"}


def test_resolve_returns_objects_in_entry_order(client: T3Client, router: Router) -> None:
    packages: list[dict[str, Any]] = [{"id": i, "label": f"P{i}"} for i in range(5)]
    router.add("GET", RESOLVE, handler=cursor_paginated([resolved(p["label"], obj=p) for p in packages]))
    assert client.smart_lists.resolve("tl-1") == packages
    # No pageSize: the server's default depends on the endpoint (50 on /super routes, else 100).
    assert dict(router.calls[0].url.params) == {}
    assert [r.url.params.get("cursor") for r in router.calls] == [None, "2", "4"]


def test_resolve_parameters(client: T3Client, router: Router) -> None:
    router.add("GET", RESOLVE, handler=cursor_paginated([]))
    assert client.smart_lists.resolve(
        "tl-1", "METRC_ACTIVE_ITEMS", mask=["id", "name"], include=["entry", "metadata"]
    ) == []
    params = router.calls[0].url.params
    assert params["t3EndpointId"] == "METRC_ACTIVE_ITEMS"
    assert params["collectionMask"] == "id,name"
    assert params.get_list("include") == ["entry", "metadata"]
    client.smart_lists.resolve("tl-1", mask="id")
    assert router.calls[1].url.params["collectionMask"] == "id"


MIXED = [
    resolved("A1", obj={"id": 1}),
    resolved("A2", "NOT_FOUND", 0),
    resolved("A3", obj={"id": 3}),
    resolved("A4", "AMBIGUOUS", 2),
    resolved("A5", "NOT_FOUND", 0),
]


def test_resolve_raises_once_every_page_is_read(client: T3Client, router: Router) -> None:
    router.add("GET", RESOLVE, handler=cursor_paginated(MIXED))
    with pytest.raises(SmartListResolveError) as info:
        client.smart_lists.resolve("tl-1")
    exc = info.value
    assert exc.errors == [
        {"handle": "A2", "reason": "NOT_FOUND", "matchCount": 0},
        {"handle": "A4", "reason": "AMBIGUOUS", "matchCount": 2},
        {"handle": "A5", "reason": "NOT_FOUND", "matchCount": 0},
    ]
    assert exc.detail == "3 of 5 entries in Smart List tl-1 didn't match exactly one object: 1 AMBIGUOUS, 2 NOT_FOUND."
    assert str(exc) == exc.detail
    assert exc.code == "SMART_LIST_UNRESOLVED_ENTRIES"
    # Every page answered 200; the error keeps the last one.
    assert len(router.calls) == 3
    assert exc.status_code == 200
    assert exc.response.request.url.params["cursor"] == "4"


def test_resolve_entries_returns_every_status_without_raising(client: T3Client, router: Router) -> None:
    router.add("GET", RESOLVE, handler=cursor_paginated(MIXED))
    assert client.smart_lists.resolve_entries("tl-1") == MIXED


def test_resolve_entries_parameters(client: T3Client, router: Router) -> None:
    router.add("GET", RESOLVE, handler=cursor_paginated([]))
    client.smart_lists.resolve_entries("tl-1", "METRC_ACTIVE_SUPERPACKAGES", mask="id", include=["labResults"])
    params = router.calls[0].url.params
    assert params["t3EndpointId"] == "METRC_ACTIVE_SUPERPACKAGES"
    assert params["collectionMask"] == "id"
    assert params.get_list("include") == ["labResults"]


# --------------------------------------------------------------------------- cursor paging


@pytest.mark.parametrize(("progress", "terminal", "shown"), [(True, False, True), (None, True, True), (False, True, False)])
def test_progress_counts_pages_without_a_total(
    client: T3Client,
    router: Router,
    bars: list[dict[str, Any]],
    monkeypatch: pytest.MonkeyPatch,
    progress: bool | None,
    terminal: bool,
    shown: bool,
) -> None:
    monkeypatch.setattr(_console, "stderr_is_terminal", lambda: terminal)
    router.add("GET", RESOLVE, handler=cursor_paginated([resolved(f"P{i}", obj={"id": i}) for i in range(5)]))
    client.smart_lists.resolve("tl-1", progress=progress)
    assert bars == [{"label": "resolving Smart List", "total": None, "enabled": shown, "advanced": 3}]


def test_one_page_shows_no_progress_bar(client: T3Client, router: Router, bars: list[dict[str, Any]]) -> None:
    router.add("GET", RESOLVE, handler=cursor_paginated([resolved("P1", obj={"id": 1})]))
    assert client.smart_lists.resolve("tl-1", progress=True) == [{"id": 1}]
    assert bars == []


@pytest.mark.parametrize(
    "body",
    [
        {"page": 1, "totalPages": 3, "data": [{"handle": "A1"}]},  # the page-numbered shape
        {"data": [], "nextCursor": "x", "hasMore": "false"},
        {"data": {}, "nextCursor": "x", "hasMore": False},
        [{"handle": "A1"}],
    ],
)
def test_a_body_that_is_not_cursor_paginated_is_a_spec_error(client: T3Client, router: Router, body: Any) -> None:
    router.add("GET", "/v2/smart-lists/{smart_list_id}/entries", json=body)
    with pytest.raises(SpecError, match=r"^GET /v2/smart-lists/tl-1/entries didn't return a cursor-paginated list\.$"):
        client.smart_lists.entries("tl-1")


@pytest.mark.parametrize("next_cursor", [None, "", 7, "same"])
def test_has_more_without_a_new_cursor_is_a_spec_error(client: T3Client, router: Router, next_cursor: Any) -> None:
    # "same" is accepted once, then repeated, which would loop forever.
    body = {"data": [{"id": "tl-1"}], "hasMore": True, **({} if next_cursor is None else {"nextCursor": next_cursor})}
    router.add("GET", "/v2/smart-lists", json=body)
    with pytest.raises(SpecError, match=r"^GET /v2/smart-lists said hasMore but gave no new nextCursor\.$"):
        client.smart_lists.list()
    assert len(router.calls) == (2 if next_cursor == "same" else 1)


def test_an_error_on_a_later_page_is_raised(client: T3Client, router: Router) -> None:
    def handler(request: httpx2.Request) -> httpx2.Response:
        if "cursor" in request.url.params:
            return httpx2.Response(404, json={"detail": "no such list"})
        return httpx2.Response(200, json={"data": [{"handle": "A1"}], "nextCursor": "c1", "hasMore": True})

    router.add("GET", "/v2/smart-lists/{smart_list_id}/entries", handler=handler)
    with pytest.raises(NotFound):
        client.smart_lists.entries("tl-1")


# --------------------------------------------------------------------------- SmartList


def test_smart_list_properties() -> None:
    owner = T3Client(auth=SecretKeyAuth("k"), spec="bundled").smart_lists
    smart_list = SmartList(owner, dict(LIST))
    assert smart_list.id == "tl-1"
    assert smart_list.name == "Room A"
    assert smart_list.license == "LIC-1"
    assert smart_list.endpoint == "METRC_ACTIVE_PACKAGES"
    assert smart_list["entryCount"] == 2
    assert repr(smart_list) == "<SmartList tl-1 'Room A' entries=2>"
    owner._client.close()


def test_smart_list_optional_properties() -> None:
    owner = T3Client(auth=SecretKeyAuth("k"), spec="bundled").smart_lists
    smart_list = SmartList(owner, {"id": 7})
    assert smart_list.id == "7"
    assert smart_list.name is None
    assert smart_list.license is None
    assert smart_list.endpoint is None
    assert repr(smart_list) == "<SmartList 7 None entries=None>"
    with pytest.raises(KeyError):
        smart_list["missing"]
    owner._client.close()


def test_smart_list_bound_methods(client: T3Client, router: Router) -> None:
    router.add("GET", "/v2/smart-lists/{smart_list_id}", json={"data": LIST})
    smart_list = client.smart_lists.get("tl-1")

    router.add("GET", "/v2/smart-lists/{smart_list_id}", json={"data": {**LIST, "entryCount": 3}})
    assert smart_list.refresh() is smart_list
    assert smart_list["entryCount"] == 3

    router.add("PATCH", "/v2/smart-lists/{smart_list_id}", json={"data": {**LIST, "name": "Renamed"}})
    assert smart_list.update(name="Renamed") is smart_list
    assert smart_list.name == "Renamed"

    router.add("POST", "/v2/smart-lists/{smart_list_id}/entries", json={"created": 1, "updated": 0})
    assert smart_list.add(["A3"]) == {"created": 1, "updated": 0}

    router.add("DELETE", "/v2/smart-lists/{smart_list_id}/entries", json={"deleted": 1})
    assert smart_list.remove(["A3"]) == {"deleted": 1}

    router.add("POST", "/v2/smart-lists/{smart_list_id}/scan", json={"scanned": 1})
    assert smart_list.scan(["A1"], scanned_at="2026-01-01T00:00:00Z") == {"scanned": 1}
    assert body_of(router.calls[-1]) == {"handles": ["A1"], "scannedAt": "2026-01-01T00:00:00Z"}

    router.add("GET", "/v2/smart-lists/{smart_list_id}/entries", handler=cursor_paginated([{"handle": "A1"}]))
    assert smart_list.entries() == [{"handle": "A1"}]

    items = [resolved("A1", obj={"id": 1}), resolved("A2", "NOT_FOUND", 0)]
    router.add("GET", RESOLVE, handler=cursor_paginated(items[:1]))
    assert smart_list.resolve("METRC_ACTIVE_PACKAGES", mask="id", include=["entry"], progress=False) == [{"id": 1}]
    params = router.calls[-1].url.params
    assert params["t3EndpointId"] == "METRC_ACTIVE_PACKAGES"
    assert params["collectionMask"] == "id"
    assert params["include"] == "entry"

    router.add("GET", RESOLVE, handler=cursor_paginated(items))
    assert smart_list.resolve_entries("METRC_ACTIVE_ITEMS", mask="id", include=["x"], progress=False) == items
    params = router.calls[-1].url.params
    assert params["t3EndpointId"] == "METRC_ACTIVE_ITEMS"
    assert params["collectionMask"] == "id"
    assert params["include"] == "x"

    assert {r.url.path.split("/")[3] for r in router.calls} == {"tl-1"}
