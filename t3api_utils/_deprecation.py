"""DeprecationWarning for the 2.2 tag list names that Smart Lists replaced."""

from __future__ import annotations

import os
import warnings
from collections.abc import Mapping
from typing import Any

# Frames inside the package are skipped, so the warning points at the caller's line.
_PACKAGE_DIR = os.path.dirname(__file__) + os.sep


def warn_renamed(old: str, new: str) -> None:
    """Warn that ``old`` is deprecated and ``new`` replaces it."""
    warnings.warn(
        f"{old} is deprecated: tag lists are now Smart Lists. Use {new} instead.",
        DeprecationWarning,
        skip_file_prefixes=(_PACKAGE_DIR,),
    )


def renamed_attribute(module: str, name: str, renamed: Mapping[str, tuple[str, Any]]) -> Any:
    """A module ``__getattr__`` body: a renamed attribute's value, with a warning.

    ``renamed`` maps each old name to the name that replaces it and the value
    the old name still returns.
    """
    if name not in renamed:
        raise AttributeError(f"module {module!r} has no attribute {name!r}")
    new, value = renamed[name]
    warn_renamed(f"{module}.{name}", new)
    return value
