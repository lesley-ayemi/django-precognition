"""Wire-protocol primitives for Laravel Precognition.

Protocol summary (as spoken by the official ``laravel-precognition`` clients):

* Request carries ``Precognition: true``.
* Optional ``Precognition-Validate-Only: name,address.city`` limits which
  fields' errors are reported.
* Server runs validation only, never the handler body.
* Invalid  -> ``422`` JSON ``{"message": ..., "errors": {field: [msgs]}}``
* Valid    -> ``204`` with ``Precognition-Success: true``
* Every precognitive response carries ``Precognition: true`` (the clients
  reject responses without it), and responses from precognition-enabled
  endpoints carry ``Vary: Precognition``.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from typing import Any

from asgiref.sync import sync_to_async
from django.conf import settings
from django.http import HttpRequest, HttpResponse, JsonResponse
from django.utils.cache import patch_vary_headers

PRECOGNITION_HEADER = "Precognition"
SUCCESS_HEADER = "Precognition-Success"
VALIDATE_ONLY_HEADER = "Precognition-Validate-Only"

EXPOSED_HEADERS = (PRECOGNITION_HEADER, SUCCESS_HEADER)
ALLOWED_REQUEST_HEADERS = (PRECOGNITION_HEADER.lower(), VALIDATE_ONLY_HEADER.lower())

_TRUTHY = {"true", "1"}


def is_precognitive(request: HttpRequest) -> bool:
    """Return True if ``request`` is a Precognition validation request."""
    cached = getattr(request, "_precognitive", None)
    if cached is not None:
        return cached
    value = request.headers.get(PRECOGNITION_HEADER, "")
    result = value.strip().lower() in _TRUTHY
    request._precognitive = result  # type: ignore[attr-defined]
    return result


def validate_only_fields(request: HttpRequest) -> list[str] | None:
    """Fields named in ``Precognition-Validate-Only``.

    ``None`` (header absent) means report every error. A present-but-empty
    header means report none, matching Laravel (the JS validator sends an
    empty header when no field has been touched yet).
    """
    raw = request.headers.get(VALIDATE_ONLY_HEADER)
    if raw is None:
        return None
    return [f.strip() for f in raw.split(",") if f.strip()]


def flatten_errors(errors: Any, prefix: str = "") -> dict[str, list[str]]:
    """Flatten Django-form / DRF error structures into dot-notation keys.

    ``{"address": {"city": ["Required"]}}`` -> ``{"address.city": ["Required"]}``
    ``{"items": [{}, {"qty": ["Bad"]}]}``   -> ``{"items.1.qty": ["Bad"]}``

    Dot notation is what the JS clients use for nested field names.
    """
    flat: dict[str, list[str]] = {}

    def join(key: Any) -> str:
        return f"{prefix}.{key}" if prefix else str(key)

    if isinstance(errors, Mapping):
        for key, value in errors.items():
            flat.update(flatten_errors(value, join(key)))
        return flat

    if isinstance(errors, (list, tuple)):
        messages: list[str] = []
        for index, item in enumerate(errors):
            if isinstance(item, (Mapping, list, tuple)):
                flat.update(flatten_errors(item, join(index)))
            else:
                messages.append(str(item))
        if messages:
            flat.setdefault(prefix, []).extend(messages)
        return flat

    # A bare message (e.g. ErrorDetail or a ValidationError string).
    flat.setdefault(prefix, []).append(str(errors))
    return flat


def filter_errors(
    errors: Mapping[str, list[str]], fields: Iterable[str] | None
) -> dict[str, list[str]]:
    """Keep only errors for ``fields`` and their nested children.

    A ``*`` segment matches any single path segment (``items.*.qty``).
    """
    if fields is None:
        return dict(errors)
    patterns = [_field_pattern(f) for f in fields]
    return {
        key: msgs for key, msgs in errors.items() if any(p.match(key) for p in patterns)
    }


def _field_pattern(field: str) -> re.Pattern[str]:
    segments = ("[^.]+" if s == "*" else re.escape(s) for s in field.split("."))
    return re.compile(r"\.".join(segments) + r"(?:\..+)?\Z")


def _summary_message(errors: Mapping[str, list[str]]) -> str:
    custom = getattr(settings, "PRECOGNITION_ERROR_MESSAGE", None)
    if custom:
        return custom
    messages = [m for msgs in errors.values() for m in msgs]
    if not messages:
        return "The given data was invalid."
    first, rest = messages[0], len(messages) - 1
    if rest == 0:
        return first
    noun = "error" if rest == 1 else "errors"
    return f"{first} (and {rest} more {noun})"


def mark_precognitive_response(response: HttpResponse) -> HttpResponse:
    response[PRECOGNITION_HEADER] = "true"
    patch_vary_headers(response, (PRECOGNITION_HEADER,))
    return response


def success_response() -> HttpResponse:
    response = HttpResponse(status=204)
    response[SUCCESS_HEADER] = "true"
    return mark_precognitive_response(response)


def error_response(errors: Mapping[str, list[str]]) -> HttpResponse:
    response = JsonResponse(
        {"message": _summary_message(errors), "errors": dict(errors)}, status=422
    )
    return mark_precognitive_response(response)


def errors_of(validator: Any) -> Any:
    """Run validation on a Django Form or DRF Serializer and return its errors.

    Anything exposing ``is_valid()`` and ``errors`` works.
    """
    validator.is_valid()
    return validator.errors


def response_for_errors(request: HttpRequest, errors: Any) -> HttpResponse:
    """Build the 204/422 precognition response for raw validation errors."""
    flat = filter_errors(flatten_errors(errors or {}), validate_only_fields(request))
    return error_response(flat) if flat else success_response()


def precognition_response(request: HttpRequest, validator: Any) -> HttpResponse | None:
    """Explicit-call API, in the style of inertia-rails ``precognition!``.

    Returns a 204/422 response if ``request`` is precognitive, else ``None``::

        def create_post(request):
            form = PostForm(request.POST)
            if response := precognition_response(request, form):
                return response
            ...  # real handling
    """
    if not is_precognitive(request):
        return None
    return response_for_errors(request, errors_of(validator))


async def aprecognition_response(request: HttpRequest, validator: Any) -> HttpResponse | None:
    """Async version of :func:`precognition_response` for ``async def`` views.

    Validation runs via ``sync_to_async``, since it may query the database::

        @precognitive
        async def create_post(request):
            form = PostForm(request.POST)
            if response := await aprecognition_response(request, form):
                return response
            ...
    """
    if not is_precognitive(request):
        return None
    return await sync_to_async(precognition_response)(request, validator)


def request_data(request: HttpRequest) -> Any:
    """Form data for ``request``, decoding JSON bodies.

    The JS clients send JSON by default; Django only populates
    ``request.POST`` for form-encoded bodies.
    """
    if request.content_type == "application/json":
        cached = getattr(request, "_precognition_json", None)
        if cached is not None:
            return cached
        try:
            data = json.loads(request.body or b"{}")
        except (ValueError, UnicodeDecodeError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        request._precognition_json = data  # type: ignore[attr-defined]
        return data
    return request.POST
