import json

import pytest

from django_precognition import filter_errors, flatten_errors
from tests.testapp.models import Post
from tests.testapp.views import SIDE_EFFECTS

PRECOG = {"HTTP_PRECOGNITION": "true"}


def only(*fields):
    return {**PRECOG, "HTTP_PRECOGNITION_VALIDATE_ONLY": ",".join(fields)}


@pytest.fixture(autouse=True)
def _reset():
    SIDE_EFFECTS.clear()


def assert_success(resp):
    assert resp.status_code == 204, resp.content
    assert resp["Precognition"] == "true"
    assert resp["Precognition-Success"] == "true"
    assert "Precognition" in resp["Vary"]


def assert_errors(resp):
    assert resp.status_code == 422, resp.content
    assert resp["Precognition"] == "true"
    assert not resp.has_header("Precognition-Success")
    assert "Precognition" in resp["Vary"]
    body = resp.json()
    assert isinstance(body["message"], str)
    return body["errors"]


# --- pure helpers ----------------------------------------------------------


def test_flatten_nested():
    errors = {
        "title": ["Required."],
        "address": {"city": ["Bad."]},
        "items": [{}, {"qty": ["Too many."]}],
        "tags": {0: ["Too long."]},
    }
    assert flatten_errors(errors) == {
        "title": ["Required."],
        "address.city": ["Bad."],
        "items.1.qty": ["Too many."],
        "tags.0": ["Too long."],
    }


def test_filter_includes_children():
    errors = {"address.city": ["x"], "address.zip": ["y"], "addressee": ["z"], "t": ["w"]}
    assert filter_errors(errors, ["address"]) == {"address.city": ["x"], "address.zip": ["y"]}
    assert filter_errors(errors, None) == errors
    assert filter_errors(errors, []) == {}


def test_filter_wildcards():
    errors = {"items.0.qty": ["a"], "items.1.qty": ["b"], "items.1.name": ["c"], "tags.2": ["d"]}
    assert filter_errors(errors, ["items.*.qty"]) == {"items.0.qty": ["a"], "items.1.qty": ["b"]}
    assert filter_errors(errors, ["tags.*"]) == {"tags.2": ["d"]}


@pytest.mark.django_db
def test_empty_validate_only_header_reports_nothing(client):
    resp = client.post("/posts/", {}, **{**PRECOG, "HTTP_PRECOGNITION_VALIDATE_ONLY": ""})
    assert_success(resp)


# --- Django Forms CBV ------------------------------------------------------


@pytest.mark.django_db
class TestFormMixin:
    def test_valid_returns_204_without_saving(self, client):
        resp = client.post("/posts/", {"title": "Hi", "body": "There"}, **PRECOG)
        assert_success(resp)
        assert Post.objects.count() == 0
        assert SIDE_EFFECTS == []

    def test_invalid_returns_422(self, client):
        errors = assert_errors(client.post("/posts/", {"title": ""}, **PRECOG))
        assert set(errors) == {"title", "body"}
        assert Post.objects.count() == 0

    def test_validate_only_filters(self, client):
        assert_success(client.post("/posts/", {"title": "Hi"}, **only("title")))
        errors = assert_errors(client.post("/posts/", {"title": "Hi"}, **only("title", "body")))
        assert set(errors) == {"body"}

    def test_non_field_errors_reported(self, client):
        errors = assert_errors(client.post("/posts/", {"title": "x", "body": "x"}, **PRECOG))
        assert errors == {"__all__": ["Title and body must differ."]}

    def test_json_body(self, client):
        resp = client.post(
            "/posts/", json.dumps({"title": "Hi", "body": "There"}),
            content_type="application/json", **PRECOG,
        )
        assert_success(resp)

    def test_unique_check_runs_against_db(self, client):
        Post.objects.create(title="Taken", body="b")
        errors = assert_errors(client.post("/posts/", {"title": "Taken", "body": "c"}, **PRECOG))
        assert "title" in errors

    def test_update_view_uses_instance(self, client):
        post = Post.objects.create(title="Mine", body="b")
        resp = client.post(f"/posts/{post.pk}/", {"title": "Mine", "body": "new"}, **PRECOG)
        assert_success(resp)  # own title doesn't trip the unique check
        post.refresh_from_db()
        assert post.body == "b"

    def test_real_submit_still_saves(self, client):
        resp = client.post("/posts/", {"title": "Hi", "body": "There"})
        assert resp.status_code == 302
        assert Post.objects.count() == 1
        assert SIDE_EFFECTS == ["form_valid"]
        assert "Precognition" in resp["Vary"]
        assert not resp.has_header("Precognition")


# --- function views --------------------------------------------------------


@pytest.mark.django_db
class TestFunctionViews:
    def test_decorator_skips_body(self, client):
        assert_success(client.post("/fbv/", {"title": "Hi", "body": "There"}, **PRECOG))
        assert_errors(client.post("/fbv/", {}, **PRECOG))
        assert SIDE_EFFECTS == []

    def test_decorator_real_request(self, client):
        assert client.post("/fbv/", {}).status_code == 201
        assert SIDE_EFFECTS == ["fbv"]

    def test_explicit_helper(self, client):
        assert_errors(client.post("/explicit/", {}, **PRECOG))
        assert SIDE_EFFECTS == []
        assert client.post("/explicit/", {}).status_code == 201


# --- middleware guard ------------------------------------------------------


@pytest.mark.django_db
class TestMiddleware:
    def test_unmarked_view_is_guarded(self, client):
        assert_success(client.post("/unmarked/", {}, **PRECOG))
        assert SIDE_EFFECTS == []

    def test_unmarked_view_runs_normally(self, client):
        resp = client.post("/unmarked/", {})
        assert resp.status_code == 201
        assert not resp.has_header("Vary") or "Precognition" not in resp["Vary"]

    def test_guard_can_be_disabled(self, client, settings):
        settings.PRECOGNITION_GUARD_UNHANDLED_VIEWS = False
        resp = client.post("/unmarked/", {}, **PRECOG)
        assert resp.status_code == 201
        assert SIDE_EFFECTS == ["unmarked"]

    def test_cors_expose_headers(self, client, settings):
        from django.http import HttpResponse

        from django_precognition.middleware import PrecognitionMiddleware

        def view(request):
            r = HttpResponse()
            r["Access-Control-Allow-Origin"] = "*"
            r["Access-Control-Expose-Headers"] = "X-Foo"
            return r

        from django.test import RequestFactory

        resp = PrecognitionMiddleware(view)(RequestFactory().get("/"))
        assert resp["Access-Control-Expose-Headers"] == "X-Foo, Precognition, Precognition-Success"


# --- DRF -------------------------------------------------------------------


@pytest.mark.django_db
class TestDRF:
    def post(self, client, url, data, **extra):
        return client.post(url, json.dumps(data), content_type="application/json", **extra)

    def test_create_valid(self, client):
        assert_success(self.post(client, "/api/posts/", {"title": "Hi", "body": "b"}, **PRECOG))
        assert Post.objects.count() == 0
        assert SIDE_EFFECTS == []

    def test_create_invalid_nested_dot_keys(self, client):
        errors = assert_errors(self.post(
            client, "/api/posts/",
            {"title": "Hi", "body": "b", "address": {"city": "", "zip": "abc"}, "tags": ["ok", "toolong"]},
            **PRECOG,
        ))
        assert set(errors) == {"address.city", "address.zip", "tags.1"}

    def test_validate_only_nested_parent(self, client):
        data = {"address": {"city": "", "zip": "12345"}}
        errors = assert_errors(self.post(client, "/api/posts/", data, **only("address")))
        assert set(errors) == {"address.city"}
        assert_success(self.post(client, "/api/posts/", data, **only("address.zip")))

    def test_patch_is_partial_and_uses_instance(self, client):
        post = Post.objects.create(title="Mine", body="b")
        resp = client.patch(
            f"/api/posts/{post.pk}/", json.dumps({"body": "new"}),
            content_type="application/json", **PRECOG,
        )
        assert_success(resp)
        post.refresh_from_db()
        assert post.body == "b"

    def test_update_missing_object_is_404(self, client):
        resp = client.put("/api/posts/999/", "{}", content_type="application/json", **PRECOG)
        assert resp.status_code == 404

    def test_permissions_run_first(self, client):
        resp = self.post(client, "/api/protected/", {"title": "Hi", "body": "b"}, **PRECOG)
        assert resp.status_code == 403

    def test_plain_apiview(self, client):
        assert_errors(self.post(client, "/api/plain/", {}, **PRECOG))
        assert_success(self.post(client, "/api/plain/", {"title": "Hi", "body": "b"}, **PRECOG))
        assert SIDE_EFFECTS == []

    def test_real_create_still_works(self, client):
        resp = self.post(client, "/api/posts/", {"title": "Hi", "body": "b"})
        assert resp.status_code == 201
        assert SIDE_EFFECTS == ["perform_create"]
        assert "Precognition" in resp["Vary"]

    def test_get_is_untouched(self, client):
        resp = client.get("/api/posts/", **PRECOG)
        assert resp.status_code == 200
