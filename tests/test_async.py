"""Async function views, driven through Django's ASGI handler (AsyncClient).

With every middleware async-capable, Django runs the whole chain in async
mode, so these tests also cover PrecognitionMiddleware's async path.
"""

import inspect

import pytest
from asgiref.sync import async_to_sync
from django.test import AsyncClient

from django_precognition.middleware import PrecognitionMiddleware
from tests.testapp import views
from tests.testapp.models import Post
from tests.testapp.views import SIDE_EFFECTS

PRECOG = {"headers": {"Precognition": "true"}}
VALID = {"title": "Hi", "body": "There"}


@pytest.fixture(autouse=True)
def _reset():
    SIDE_EFFECTS.clear()


def post(path, data, **extra):
    return async_to_sync(AsyncClient().post)(path, data, **extra)


def test_decorated_views_stay_coroutine_functions():
    # Django dispatches on this; a sync wrapper would hand it a coroutine.
    for view in (views.async_create, views.async_edit, views.async_explicit):
        assert inspect.iscoroutinefunction(view)


def test_middleware_is_async_capable():
    assert PrecognitionMiddleware.async_capable and PrecognitionMiddleware.sync_capable


@pytest.mark.django_db(transaction=True)
class TestAsyncViews:
    def test_valid_returns_204_without_running_view(self):
        resp = post("/async/", VALID, **PRECOG)
        assert resp.status_code == 204
        assert resp["Precognition"] == "true"
        assert resp["Precognition-Success"] == "true"
        assert "Precognition" in resp["Vary"]
        assert SIDE_EFFECTS == []

    def test_invalid_returns_422(self):
        resp = post("/async/", {}, **PRECOG)
        assert resp.status_code == 422
        assert set(resp.json()["errors"]) == {"title", "body"}

    def test_validation_can_query_the_db(self):
        Post.objects.create(title="Taken", body="b")
        resp = post("/async/", {"title": "Taken", "body": "c"}, **PRECOG)
        assert resp.status_code == 422
        assert "title" in resp.json()["errors"]

    def test_real_request_runs_view(self):
        resp = post("/async/", VALID)
        assert resp.status_code == 201
        assert SIDE_EFFECTS == ["async"]
        assert "Precognition" in resp["Vary"]

    def test_async_get_form(self):
        existing = Post.objects.create(title="Mine", body="b")
        resp = post(f"/async/{existing.pk}/", {"title": "Mine", "body": "x"}, **PRECOG)
        assert resp.status_code == 204
        assert SIDE_EFFECTS == []

    def test_aprecognition_response(self):
        assert post("/async-explicit/", {}, **PRECOG).status_code == 422
        assert SIDE_EFFECTS == []
        assert post("/async-explicit/", VALID).status_code == 201
        assert SIDE_EFFECTS == ["async_explicit"]

    def test_unmarked_async_view_is_guarded(self):
        resp = post("/async-unmarked/", {}, **PRECOG)
        assert resp.status_code == 204
        assert resp["Precognition-Success"] == "true"
        assert SIDE_EFFECTS == []


def test_async_get_form_on_sync_view_is_rejected():
    from django_precognition import precognitive

    async def get_form(request):
        return None

    with pytest.raises(TypeError, match="async get_form needs an async view"):

        @precognitive(get_form=get_form)
        def view(request):
            pass
