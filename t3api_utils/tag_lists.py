"""Deprecated: the 2.2 module for Smart Lists. Use :mod:`t3api_utils.smart_lists`.

Every public name from 2.2 still works and warns with ``DeprecationWarning``.
``TagLists`` still calls ``/v2/tag-lists``, and ``TagList`` is
:class:`~t3api_utils.smart_lists.SmartList`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from t3api_utils import _deprecation, _tag_lists, smart_lists

if TYPE_CHECKING:
    from t3api_utils._tag_lists import BASE, TagLists
    from t3api_utils.smart_lists import (
        ENTRIES_PER_REQUEST,
        FOUND,
        PAGE_SIZE,
        Entry,
        Visibility,
        normalize_entries,
        read_handles,
    )
    from t3api_utils.smart_lists import SmartList as TagList

    MAX_ENTRIES = ENTRIES_PER_REQUEST

__all__ = [
    "BASE",
    "ENTRIES_PER_REQUEST",
    "FOUND",
    "MAX_ENTRIES",
    "PAGE_SIZE",
    "Entry",
    "TagList",
    "TagLists",
    "Visibility",
    "normalize_entries",
    "read_handles",
]

_NEW = "t3api_utils.smart_lists"
_UNCHANGED = ("ENTRIES_PER_REQUEST", "PAGE_SIZE", "FOUND", "Visibility", "Entry", "normalize_entries", "read_handles")
_RENAMED: dict[str, tuple[str, Any]] = {
    "TagLists": (f"{_NEW}.SmartLists", _tag_lists.TagLists),
    "TagList": (f"{_NEW}.SmartList", smart_lists.SmartList),
    "BASE": (f"{_NEW}.BASE", _tag_lists.BASE),
    "MAX_ENTRIES": (f"{_NEW}.ENTRIES_PER_REQUEST", smart_lists.ENTRIES_PER_REQUEST),
    **{name: (f"{_NEW}.{name}", getattr(smart_lists, name)) for name in _UNCHANGED},
}


def __getattr__(name: str) -> Any:
    return _deprecation.renamed_attribute(__name__, name, _RENAMED)
