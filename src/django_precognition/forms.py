"""Django Forms integration: a CBV mixin and a function-view decorator."""

from __future__ import annotations

import functools
from collections.abc import Callable
from typing import Any

from asgiref.sync import iscoroutinefunction, markcoroutinefunction, sync_to_async
from django.http import HttpRequest, HttpResponse
from django.utils.cache import patch_vary_headers

from .core import (
    PRECOGNITION_HEADER,
    combine,
    form_data,
    is_precognitive,
    response_for_errors,
)


class PrecognitionFormMixin:
    """Add Precognition to ``FormView``, ``CreateView`` and ``UpdateView``.

    The form is built and validated exactly as for a real submit
    (``get_form()`` -> ``is_valid()``), then ``form_valid`` / ``form_invalid``
    are intercepted, so ``form.save()`` and any side effects in
    ``form_valid`` never run.

    Put it first in the bases::

        class PostCreate(PrecognitionFormMixin, CreateView): ...
    """

    precognitive = True

    def dispatch(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        response = super().dispatch(request, *args, **kwargs)  # type: ignore[misc]
        patch_vary_headers(response, (PRECOGNITION_HEADER,))
        return response

    def get_form_kwargs(self) -> dict[str, Any]:
        kwargs = super().get_form_kwargs()  # type: ignore[misc]
        request = self.request  # type: ignore[attr-defined]
        if "data" in kwargs:
            kwargs["data"], kwargs["files"] = form_data(
                request, self.get_form_class()  # type: ignore[attr-defined]
            )
        return kwargs

    def get_precognition_formsets(self, form: Any) -> dict[str, Any]:
        """Formsets to validate with the form, keyed by the field name the
        client uses (``{"items": ItemFormSet(...)}`` -> ``items.0.qty``).

        Build them from :func:`formset_data` if the client sends a list.
        """
        return {}

    def _precognize(self, handler: Callable[..., HttpResponse], *args: Any, **kwargs: Any) -> HttpResponse:
        request = self.request  # type: ignore[attr-defined]
        if is_precognitive(request):

            def respond(form: Any) -> HttpResponse:
                validator = combine(form, **self.get_precognition_formsets(form))
                validator.is_valid()
                return response_for_errors(request, validator.errors)

            # Shadow form_valid/form_invalid on the instance, so even a
            # subclass override with side effects before super() is skipped.
            # The parent's post() still runs its setup (e.g. UpdateView sets
            # self.object) and builds/validates the form normally.
            self.form_valid = respond  # type: ignore[method-assign]
            self.form_invalid = respond  # type: ignore[method-assign]
        return handler(request, *args, **kwargs)

    def post(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        return self._precognize(super().post, *args, **kwargs)  # type: ignore[misc]

    def put(self, request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
        return self._precognize(super().put, *args, **kwargs)  # type: ignore[misc]


def formset_data(items: Any, prefix: str, *, initial: int = 0) -> dict[str, Any]:
    """Turn a list of row dicts from the client into formset input.

    ``formset_data([{"qty": 1}, {"qty": 2}], "items")`` gives the
    ``items-0-qty`` keys and the management form (``items-TOTAL_FORMS``...).
    Bind it with the same ``prefix``. For model formsets, pass ``initial``:
    the number of leading rows that are existing objects (with their ``id``).
    """
    rows = items if isinstance(items, (list, tuple)) else []
    data: dict[str, Any] = {
        f"{prefix}-TOTAL_FORMS": str(len(rows)),
        f"{prefix}-INITIAL_FORMS": str(initial),
    }
    for index, row in enumerate(rows):
        if isinstance(row, dict):
            for key, value in row.items():
                data[f"{prefix}-{index}-{key}"] = value
    return data


FormFactory = Callable[..., Any]


def precognitive(
    view: Callable[..., HttpResponse] | None = None,
    *,
    form_class: type | None = None,
    get_form: FormFactory | None = None,
) -> Any:
    """Decorate a function view so precognitive requests only validate.

    Three forms::

        @precognitive(form_class=PostForm)
        def create_post(request): ...

        @precognitive(get_form=lambda request, pk: PostForm(
            request.POST, instance=get_object_or_404(Post, pk=pk)))
        def edit_post(request, pk): ...

        @precognitive          # marks the view; you call precognition_response()
        def custom(request): ...

    With ``form_class`` the form is bound via :func:`form_data` (JSON and the
    clients' multipart encoding are decoded). The view body is never called for a
    precognitive request.

    ``async def`` views are supported: the wrapper stays a coroutine function
    and form building/validation run via ``sync_to_async``. ``get_form`` may
    itself be ``async`` when the view is.
    """
    if form_class is not None and get_form is not None:
        raise TypeError("Pass form_class or get_form, not both.")

    handles_validation = form_class is not None or get_form is not None

    def build_form(request: HttpRequest, *args: Any, **kwargs: Any) -> Any:
        if get_form is not None:
            return get_form(request, *args, **kwargs)
        assert form_class is not None
        data, files = form_data(request, form_class)
        return form_class(data=data, files=files)

    def validate(request: HttpRequest, form: Any) -> HttpResponse:
        form.is_valid()
        return response_for_errors(request, form.errors)

    def decorator(func: Callable[..., Any]) -> Callable[..., Any]:
        if iscoroutinefunction(func):

            @functools.wraps(func)
            async def async_wrapper(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
                if is_precognitive(request) and handles_validation:
                    if get_form is not None and iscoroutinefunction(get_form):
                        form = await get_form(request, *args, **kwargs)
                    else:
                        form = await sync_to_async(build_form)(request, *args, **kwargs)
                    # Validation may query the DB (unique checks, ModelChoiceField).
                    response = await sync_to_async(validate)(request, form)
                else:
                    response = await func(request, *args, **kwargs)
                patch_vary_headers(response, (PRECOGNITION_HEADER,))
                return response

            wrapper: Callable[..., Any] = markcoroutinefunction(async_wrapper)
        else:
            if get_form is not None and iscoroutinefunction(get_form):
                raise TypeError("An async get_form needs an async view.")

            @functools.wraps(func)
            def wrapper(request: HttpRequest, *args: Any, **kwargs: Any) -> HttpResponse:
                if is_precognitive(request) and handles_validation:
                    response = validate(request, build_form(request, *args, **kwargs))
                else:
                    response = func(request, *args, **kwargs)
                patch_vary_headers(response, (PRECOGNITION_HEADER,))
                return response

        wrapper.precognitive = True  # type: ignore[attr-defined]
        return wrapper

    if view is not None:
        return decorator(view)
    return decorator
