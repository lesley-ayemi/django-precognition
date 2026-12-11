"""Site-wide Precognition middleware.

Responsibilities:

1. **Guard**: a precognitive request that reaches a view *without*
   Precognition support is answered with 204 + ``Precognition-Success``
   instead of running the view, so a stray validation request can never
   trigger side effects (Laravel behaves the same way). Disable with
   ``PRECOGNITION_GUARD_UNHANDLED_VIEWS = False``.
2. **Headers**: every response to a precognitive request gets
   ``Precognition: true``; responses from precognition-enabled views get
   ``Vary: Precognition``.
3. **CORS**: if the response is a CORS response (has
   ``Access-Control-Allow-Origin``), ``Precognition`` and
   ``Precognition-Success`` are added to ``Access-Control-Expose-Headers``.

Place it after ``corsheaders.middleware.CorsMiddleware`` in ``MIDDLEWARE``
(so it processes the response first and CorsMiddleware does not overwrite
the exposed headers), or simply add the headers to ``CORS_EXPOSE_HEADERS``.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from asgiref.sync import iscoroutinefunction, markcoroutinefunction
from django.conf import settings
from django.http import HttpRequest, HttpResponse
from django.utils.cache import patch_vary_headers

from .core import (
    EXPOSED_HEADERS,
    PRECOGNITION_HEADER,
    is_precognitive,
    mark_precognitive_response,
    success_response,
)


def view_supports_precognition(view_func: Callable[..., Any]) -> bool:
    if getattr(view_func, "precognitive", False):
        return True
    for attr in ("view_class", "cls"):
        klass = getattr(view_func, attr, None)
        if klass is not None and getattr(klass, "precognitive", False):
            return True
    return False


class PrecognitionMiddleware:
    """Works in both sync (WSGI) and async (ASGI) middleware chains."""

    sync_capable = True
    async_capable = True

    def __init__(self, get_response: Callable[[HttpRequest], Any]) -> None:
        self.get_response = get_response
        self.is_async = iscoroutinefunction(get_response)
        if self.is_async:
            markcoroutinefunction(self)

    def __call__(self, request: HttpRequest) -> Any:
        if self.is_async:
            return self.__acall__(request)
        return self.process_response(request, self.get_response(request))

    async def __acall__(self, request: HttpRequest) -> HttpResponse:
        return self.process_response(request, await self.get_response(request))

    def process_response(self, request: HttpRequest, response: HttpResponse) -> HttpResponse:
        if getattr(request, "_precognition_view", False) or is_precognitive(request):
            patch_vary_headers(response, (PRECOGNITION_HEADER,))
        if is_precognitive(request):
            mark_precognitive_response(response)
        if response.has_header("Access-Control-Allow-Origin"):
            self._expose_headers(response)
        return response

    def process_view(
        self,
        request: HttpRequest,
        view_func: Callable[..., Any],
        view_args: Any,
        view_kwargs: Any,
    ) -> HttpResponse | None:
        supported = view_supports_precognition(view_func)
        request._precognition_view = supported  # type: ignore[attr-defined]
        if (
            is_precognitive(request)
            and not supported
            and getattr(settings, "PRECOGNITION_GUARD_UNHANDLED_VIEWS", True)
        ):
            return success_response()
        return None

    @staticmethod
    def _expose_headers(response: HttpResponse) -> None:
        existing = [
            h.strip()
            for h in response.get("Access-Control-Expose-Headers", "").split(",")
            if h.strip()
        ]
        lower = {h.lower() for h in existing}
        existing += [h for h in EXPOSED_HEADERS if h.lower() not in lower]
        response["Access-Control-Expose-Headers"] = ", ".join(existing)
