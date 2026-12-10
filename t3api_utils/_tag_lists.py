"""What the deprecated ``client.tag_lists`` returns: Smart Lists through their 2.2 paths."""

from __future__ import annotations

from t3api_utils.smart_lists import SmartLists

BASE = "/v2/tag-lists"


class TagLists(SmartLists):
    """``client.tag_lists``, the deprecated 2.2 name for :class:`~t3api_utils.smart_lists.SmartLists`.

    It works exactly as it did in 2.2: it calls ``/v2/tag-lists``, and
    ``resolve()`` raises with the code ``TAG_LIST_UNRESOLVED_ENTRIES``.
    """

    _base = BASE
    _noun = "tag list"
    _repr_name = "TagList"
    _unresolved_code = "TAG_LIST_UNRESOLVED_ENTRIES"
