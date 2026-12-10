"""The deprecated 2.2 tag list names: each warns, then works exactly as in 2.2."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from types import ModuleType
from typing import Any

import pytest

import t3api_utils as t3
import t3api_utils.errors
import t3api_utils.tag_lists
from t3api_utils import smart_lists
from t3api_utils._tag_lists import TagLists
from t3api_utils.client import T3Client
from t3api_utils.errors import SmartListResolveError
from t3api_utils.smart_lists import SmartList, SmartLists
from tests.conftest import Router, cursor_paginated

LIST = {"id": "tl-1", "name": "Room A", "licenseNumber": "LIC-1", "entryCount": 2}
FOUND = {"handle": "A1", "status": "FOUND", "matchCount": 1, "object": {"id": 1}}
MISSING = {"handle": "A2", "status": "NOT_FOUND", "matchCount": 0, "object": None}


@contextmanager
def deprecated(old: str, new: str, count: int = 1) -> Iterator[None]:
    """Expect ``count`` DeprecationWarnings naming ``old`` and ``new``, each pointing at this file."""
    with pytest.warns(DeprecationWarning) as record:
        yield
    message = f"{old} is deprecated: tag lists are now Smart Lists. Use {new} instead."
    assert [str(w.message) for w in record] == [message] * count
    assert {w.filename for w in record} == {__file__}


@pytest.fixture
def tag_lists(client: T3Client) -> TagLists:
    with deprecated("client.tag_lists", "client.smart_lists"):
        return client.tag_lists


# --------------------------------------------------------------------------- module names


@pytest.mark.parametrize(
    ("name", "value"),
    [("TagList", SmartList), ("TagListResolveError", SmartListResolveError)],
)
def test_package_names(name: str, value: Any) -> None:
    new = name.replace("Tag", "Smart")
    with deprecated(f"t3api_utils.{name}", f"t3api_utils.{new}"):
        assert getattr(t3, name) is value
    assert name not in t3.__all__
    assert new in t3.__all__


def test_from_import_warns_at_the_import_line() -> None:
    # Importing a name from a package looks it up twice, so it warns twice from the same line.
    # Python's default filter shows a warning once per line.
    with deprecated("t3api_utils.TagList", "t3api_utils.SmartList", count=2):
        from t3api_utils import TagList
    assert TagList is SmartList


def test_errors_module_name() -> None:
    with deprecated("t3api_utils.errors.TagListResolveError", "t3api_utils.errors.SmartListResolveError"):
        from t3api_utils.errors import TagListResolveError
    assert TagListResolveError is SmartListResolveError
    assert "TagListResolveError" not in t3api_utils.errors.__all__


TAG_LISTS_MODULE = [
    ("TagLists", "SmartLists", TagLists),
    ("TagList", "SmartList", SmartList),
    ("BASE", "BASE", "/v2/tag-lists"),
    ("MAX_ENTRIES", "ENTRIES_PER_REQUEST", 5000),
    ("ENTRIES_PER_REQUEST", "ENTRIES_PER_REQUEST", 5000),
    ("PAGE_SIZE", "PAGE_SIZE", 500),
    ("FOUND", "FOUND", "FOUND"),
    ("Visibility", "Visibility", smart_lists.Visibility),
    ("Entry", "Entry", smart_lists.Entry),
    ("normalize_entries", "normalize_entries", smart_lists.normalize_entries),
    ("read_handles", "read_handles", smart_lists.read_handles),
]


@pytest.mark.parametrize(("name", "new", "value"), TAG_LISTS_MODULE)
def test_tag_lists_module_names(name: str, new: str, value: Any) -> None:
    with deprecated(f"t3api_utils.tag_lists.{name}", f"t3api_utils.smart_lists.{new}"):
        assert getattr(t3api_utils.tag_lists, name) == value


def test_tag_lists_module_lists_every_2_2_name() -> None:
    assert sorted(t3api_utils.tag_lists.__all__) == sorted(name for name, _, _ in TAG_LISTS_MODULE)


@pytest.mark.parametrize("module", [t3, t3api_utils.errors, t3api_utils.tag_lists])
def test_unknown_names_raise_attribute_error_without_warning(module: ModuleType) -> None:
    with pytest.raises(AttributeError, match=rf"^module '{module.__name__}' has no attribute 'nope'$"):
        getattr(module, "nope")


# --------------------------------------------------------------------------- client.tag_lists


def test_client_tag_lists_calls_the_2_2_paths(tag_lists: TagLists, router: Router) -> None:
    assert isinstance(tag_lists, SmartLists)
    router.add("GET", "/v2/tag-lists", handler=cursor_paginated([{"id": "tl-1"}]))
    router.add("POST", "/v2/tag-lists", json={"data": LIST})
    router.add("GET", "/v2/tag-lists/{id}", json={"data": LIST})
    router.add("PATCH", "/v2/tag-lists/{id}", json={"data": LIST})
    router.add("POST", "/v2/tag-lists/{id}/entries", json={"created": 1, "updated": 0})
    router.add("DELETE", "/v2/tag-lists/{id}/entries", json={"deleted": 1})
    router.add("POST", "/v2/tag-lists/{id}/scan", json={"scanned": 1})
    router.add("GET", "/v2/tag-lists/{id}/entries", handler=cursor_paginated([{"handle": "A1"}]))
    router.add("GET", "/v2/tag-lists/{id}/resolve", handler=cursor_paginated([FOUND]))

    assert tag_lists.list(license="LIC-1") == [{"id": "tl-1"}]
    tag_list = tag_lists.create("Room A", license="LIC-1", handles=["A1"])
    assert repr(tag_list) == "<TagList tl-1 'Room A' entries=2>"
    assert tag_lists.get("tl-1").data == LIST
    tag_list.refresh()
    tag_list.update(name="Room A")
    assert tag_list.add(["A2"]) == {"created": 1, "updated": 0}
    assert tag_list.remove(["A2"]) == {"deleted": 1}
    assert tag_list.scan(["A1"]) == {"scanned": 1}
    assert tag_list.entries() == [{"handle": "A1"}]
    assert tag_list.resolve() == [{"id": 1}]
    assert tag_list.resolve_entries() == [FOUND]

    assert len(router.calls) == 11
    assert {r.url.path.split("/")[2] for r in router.calls} == {"tag-lists"}


def test_client_tag_lists_resolve_raises_with_the_2_2_code(tag_lists: TagLists, router: Router) -> None:
    router.add("GET", "/v2/tag-lists/{id}/resolve", handler=cursor_paginated([FOUND, MISSING]))
    with pytest.raises(SmartListResolveError) as info:
        tag_lists.resolve("tl-1")
    assert info.value.code == "TAG_LIST_UNRESOLVED_ENTRIES"
    assert info.value.detail == "1 of 2 entries in tag list tl-1 didn't match exactly one object: 1 NOT_FOUND."


def test_a_2_2_script_still_runs(client: T3Client, router: Router) -> None:
    router.add("GET", "/v2/tag-lists/{id}", json={"data": LIST})
    router.add("GET", "/v2/tag-lists/{id}/resolve", handler=cursor_paginated([FOUND, MISSING]))
    caught: SmartListResolveError | None = None
    with pytest.warns(DeprecationWarning) as record:
        tag_list = client.tag_lists.get("tl-1")
        assert isinstance(tag_list, t3.TagList)
        try:
            tag_list.resolve()
        except t3.TagListResolveError as exc:
            caught = exc
    assert len(record) == 3
    assert caught is not None
    assert caught.errors == [{"handle": "A2", "reason": "NOT_FOUND", "matchCount": 0}]
