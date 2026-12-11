"""Django REST Framework integration.

``PrecognitionMixin`` hooks into ``APIView.initial()``, which runs after
authentication, permission and throttle checks (DRF's equivalent of Laravel
route middleware) and before the handler. For a precognitive write request it
validates the serializer and short-circuits with 204/422, so ``perform_create``
/ ``perform_update`` / ``serializer.save()`` never run.
"""

from __future__ import annotations

from typing import Any

from django.http import HttpResponse
from django.utils.cache import patch_vary_headers
from django.utils.datastructures import MultiValueDict
from rest_framework.parsers import DataAndFiles, MultiPartParser

from .core import PRECOGNITION_HEADER, is_precognitive, response_for_errors
from .multipart import has_bracket_keys, nest

WRITE_METHODS = frozenset({"POST", "PUT", "PATCH"})


class NestedMultiPartParser(MultiPartParser):
    """``MultiPartParser`` that understands the JS clients' bracket keys.

    ``address[city]``, ``tags[0]`` and ``items[0][qty]`` become nested
    dicts and lists, with uploaded files placed at their paths, so nested
    serializers and ``ListField`` validate the same as with a JSON body.
    Payloads without bracket keys are returned unchanged.
    """

    def parse(self, stream: Any, media_type: Any = None, parser_context: Any = None) -> Any:
        result = super().parse(stream, media_type, parser_context)
        if not has_bracket_keys(result.data, result.files):
            return result
        # Files are placed in the nested data (request.data). Leaving them in
        # `files` too would make DRF merge them in again under their raw keys,
        # so request.FILES is empty for bracket-encoded payloads.
        return DataAndFiles(nest([result.data, result.files]), MultiValueDict())


class _ShortCircuit(Exception):
    def __init__(self, response: HttpResponse) -> None:
        self.response = response


class PrecognitionMixin:
    """Add Precognition to any DRF view or viewset.

    Works out of the box with ``GenericAPIView`` subclasses (``CreateAPIView``,
    ``ModelViewSet``...). For a plain ``APIView`` set
    ``precognition_serializer_class`` or override
    ``get_precognition_serializer()``.

    PUT/PATCH on a detail route validates against ``get_object()`` (which also
    runs object-level permissions); PATCH validates partially.
    """

    precognitive = True
    precognition_serializer_class: type | None = None
    #: Swap DRF's MultiPartParser for NestedMultiPartParser, so multipart
    #: requests from the JS clients parse the same way for validation and
    #: for the real submit.
    precognition_nested_multipart = True

    # -- hooks ---------------------------------------------------------------

    def get_precognition_instance(self) -> Any:
        method = self.request.method  # type: ignore[attr-defined]
        if method not in ("PUT", "PATCH") or not hasattr(self, "get_object"):
            return None
        lookup = getattr(self, "lookup_url_kwarg", None) or getattr(self, "lookup_field", "pk")
        if lookup not in getattr(self, "kwargs", {}):
            return None
        return self.get_object()

    def get_precognition_serializer(self) -> Any:
        request = self.request  # type: ignore[attr-defined]
        kwargs: dict[str, Any] = {"data": request.data}
        instance = self.get_precognition_instance()
        if instance is not None:
            kwargs["instance"] = instance
        if request.method == "PATCH":
            kwargs["partial"] = True

        if self.precognition_serializer_class is not None:
            context = (
                self.get_serializer_context()  # type: ignore[attr-defined]
                if hasattr(self, "get_serializer_context")
                else {"request": request, "view": self}
            )
            return self.precognition_serializer_class(context=context, **kwargs)
        if hasattr(self, "get_serializer"):
            return self.get_serializer(**kwargs)  # type: ignore[attr-defined]
        raise NotImplementedError(
            f"{type(self).__name__} needs precognition_serializer_class or "
            "get_precognition_serializer() to support Precognition."
        )

    def should_precognize(self, request: Any) -> bool:
        return is_precognitive(request) and request.method in WRITE_METHODS

    # -- DRF plumbing --------------------------------------------------------

    def get_parsers(self) -> list[Any]:
        parsers = super().get_parsers()  # type: ignore[misc]
        if not self.precognition_nested_multipart:
            return parsers
        return [
            NestedMultiPartParser() if type(p) is MultiPartParser else p for p in parsers
        ]

    def initial(self, request: Any, *args: Any, **kwargs: Any) -> None:
        super().initial(request, *args, **kwargs)  # type: ignore[misc]
        if self.should_precognize(request):
            serializer = self.get_precognition_serializer()
            serializer.is_valid()
            raise _ShortCircuit(response_for_errors(request, serializer.errors))

    def handle_exception(self, exc: Exception) -> Any:
        if isinstance(exc, _ShortCircuit):
            return exc.response
        return super().handle_exception(exc)  # type: ignore[misc]

    def finalize_response(self, request: Any, response: Any, *args: Any, **kwargs: Any) -> Any:
        response = super().finalize_response(request, response, *args, **kwargs)  # type: ignore[misc]
        patch_vary_headers(response, (PRECOGNITION_HEADER,))
        return response
