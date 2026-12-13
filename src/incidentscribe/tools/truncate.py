"""Cap tool output before it reaches a prompt.

A log search can return thousands of lines. Left alone it blows the context
window, costs money and buries the one line that matters. Truncation happens
here, once, rather than in each caller remembering to do it.
"""

from __future__ import annotations

from typing import Any

_ELLIPSIS = " …[truncated]"


def truncate_value(value: Any, limit: int) -> tuple[Any, bool]:
    """Cap every string inside `value`. Returns the value and whether it was cut."""
    if isinstance(value, str):
        if len(value) <= limit:
            return value, False
        return value[:limit] + _ELLIPSIS, True

    if isinstance(value, dict):
        out: dict[str, Any] = {}
        cut = False
        for key, item in value.items():
            out[key], item_cut = truncate_value(item, limit)
            cut = cut or item_cut
        return out, cut

    if isinstance(value, list):
        items = []
        cut = False
        for item in value:
            new_item, item_cut = truncate_value(item, limit)
            items.append(new_item)
            cut = cut or item_cut
        return items, cut

    return value, False


def cap_list(value: dict[str, Any], key: str, max_items: int) -> tuple[dict[str, Any], bool]:
    """Keep at most `max_items` of `value[key]`, which is where the bulk lives."""
    items = value.get(key)
    if not isinstance(items, list) or len(items) <= max_items:
        return value, False
    return {**value, key: items[:max_items]}, True
