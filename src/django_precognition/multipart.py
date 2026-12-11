"""Decode the multipart encoding used by the Precognition / Inertia clients.

When a payload contains files, the JS clients switch from JSON to
``multipart/form-data`` and encode structure PHP-style::

    address[city]=Paris   tags[0]=a   tags[1]=b   items[0][qty]=2   agree=0

Booleans are sent as ``"1"`` / ``"0"``. Django does not understand bracket
keys, and its checkbox widget reads ``"0"`` as True. These helpers turn the
payload back into what Django Forms and DRF expect.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

from django.http import QueryDict
from django.utils.datastructures import MultiValueDict

_KEY = re.compile(r"^([^\[\]]+)((?:\[[^\[\]]*\])+)$")
_SEGMENT = re.compile(r"\[([^\[\]]*)\]")


def split_key(key: str) -> list[str] | None:
    """``"items[0][qty]"`` -> ``["items", "0", "qty"]``; None if no brackets."""
    match = _KEY.match(key)
    if not match:
        return None
    return [match.group(1), *_SEGMENT.findall(match.group(2))]


def has_bracket_keys(*sources: MultiValueDict | None) -> bool:
    return any(split_key(k) for s in sources if s for k in s.keys())


# -- nested (DRF) -----------------------------------------------------------


def nest(sources: Iterable[MultiValueDict]) -> dict[str, Any]:
    """Build nested dicts/lists from bracket keys (data and files together).

    A plain key sent several times keeps all its values as a list.
    """
    root: dict[str, Any] = {}
    for source in sources:
        for key, values in source.lists():
            path = split_key(key) or [key]
            value: Any = values if len(values) > 1 and len(path) == 1 else values[-1]
            if path[-1] == "" and len(values) > 1:
                for v in values:
                    _assign(root, path, v)
            else:
                _assign(root, path, value)
    return _listify(root)


def _assign(node: dict[str, Any], path: list[str], value: Any) -> None:
    for i, segment in enumerate(path):
        if segment == "":  # "tags[]" -> next index
            segment = str(len(node))
        if i == len(path) - 1:
            node[segment] = value
        else:
            child = node.get(segment)
            if not isinstance(child, dict):
                child = node[segment] = {}
            node = child


def _listify(value: Any) -> Any:
    if not isinstance(value, dict):
        return value
    converted = {k: _listify(v) for k, v in value.items()}
    if converted and all(k.isdigit() for k in converted):
        return [converted[k] for k in sorted(converted, key=int)]
    return converted


# -- flat (Django Forms) ----------------------------------------------------


def flatten_for_form(source: MultiValueDict, cls: type = QueryDict) -> MultiValueDict:
    """Map bracket keys onto Django form conventions.

    ``tags[0]``, ``tags[1]`` (or ``tags[]``) -> repeated ``tags`` (what
    MultipleChoiceField and multi-file fields read); deeper structure
    -> dot keys (``address[city]`` -> ``address.city``).
    """
    out = cls(mutable=True) if cls is QueryDict else cls()
    for key, values in source.lists():
        path = split_key(key)
        if path is None:
            name = key
        elif len(path) == 2 and (path[1] == "" or path[1].isdigit()):
            name = path[0]
        else:
            name = ".".join(path)
        for value in values:
            out.appendlist(name, value)
    return out


_BOOL_STRINGS = {"1": "true", "0": "false"}


def fix_boolean_strings(data: MultiValueDict, form_class: type | None) -> None:
    """Turn the clients' ``"1"``/``"0"`` into ``"true"``/``"false"`` for boolean fields."""
    if form_class is None:
        return
    from django import forms

    for name, field in getattr(form_class, "base_fields", {}).items():
        if isinstance(field, (forms.BooleanField, forms.NullBooleanField)) and name in data:
            value = data.get(name)
            if value in _BOOL_STRINGS:
                data[name] = _BOOL_STRINGS[value]


def normalize_form_data(
    data: MultiValueDict, files: MultiValueDict, form_class: type | None = None
) -> tuple[MultiValueDict, MultiValueDict]:
    """Return ``(data, files)`` ready to bind to ``form_class``."""
    if has_bracket_keys(data, files):
        data = flatten_for_form(data)
        files = flatten_for_form(files, MultiValueDict)
    else:
        data = data.copy()
    fix_boolean_strings(data, form_class)
    return data, files
