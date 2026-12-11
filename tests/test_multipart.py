"""Multipart requests encoded the way the JS clients encode them.

With files present the clients send ``multipart/form-data`` with PHP-style
keys (``address[city]``, ``tags[0]``) and booleans as ``"1"``/``"0"``.
"""

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.http import QueryDict
from django.utils.datastructures import MultiValueDict

from django_precognition.multipart import flatten_for_form, nest, normalize_form_data, split_key
from tests.testapp.views import SIDE_EFFECTS, UploadForm

PRECOG = {"HTTP_PRECOGNITION": "true"}


def only(*fields):
    return {**PRECOG, "HTTP_PRECOGNITION_VALIDATE_ONLY": ",".join(fields)}


def small(name="a.png", content=b"tiny"):
    return SimpleUploadedFile(name, content, content_type="image/png")


def big(name="big.png"):
    return SimpleUploadedFile(name, b"x" * 100, content_type="image/png")


@pytest.fixture(autouse=True)
def _reset():
    SIDE_EFFECTS.clear()


# --- decoding --------------------------------------------------------------


def test_split_key():
    assert split_key("items[0][qty]") == ["items", "0", "qty"]
    assert split_key("tags[]") == ["tags", ""]
    assert split_key("title") is None


def test_nest_builds_dicts_and_lists():
    data = QueryDict("title=Hi&address[city]=Paris&tags[0]=a&tags[1]=b&items[1][qty]=2&items[0][qty]=1&many=x&many=y")
    assert nest([data]) == {
        "title": "Hi",
        "address": {"city": "Paris"},
        "tags": ["a", "b"],
        "items": [{"qty": "1"}, {"qty": "2"}],
        "many": ["x", "y"],
    }


def test_nest_places_files():
    f = small()
    assert nest([QueryDict("a=1"), MultiValueDict({"docs[0]": [f]})]) == {"a": "1", "docs": [f]}


def test_nest_empty_brackets_append():
    assert nest([QueryDict("tags[]=a&tags[]=b")]) == {"tags": ["a", "b"]}


def test_flatten_for_form():
    flat = flatten_for_form(QueryDict("tags[0]=a&tags[1]=b&address[city]=Paris&title=Hi"))
    assert flat.getlist("tags") == ["a", "b"]
    assert flat["address.city"] == "Paris"
    assert flat["title"] == "Hi"


def test_boolean_strings_fixed_only_for_boolean_fields():
    data, _ = normalize_form_data(QueryDict("agree=0&name=0"), MultiValueDict(), UploadForm)
    assert data["agree"] == "false"
    assert data["name"] == "0"


# --- Django Forms ----------------------------------------------------------


@pytest.mark.django_db
class TestFormsMultipart:
    def test_valid_multipart_with_bracket_arrays(self, client):
        resp = client.post("/upload/", {
            "name": "Ann", "avatar": small(), "agree": "1", "tags[0]": "a", "tags[1]": "b",
        }, **PRECOG)
        assert resp.status_code == 204, resp.content

    def test_false_checkbox_is_false(self, client):
        # Django's CheckboxInput would read "0" as True and pass validation.
        resp = client.post("/upload/", {"name": "Ann", "avatar": small(), "agree": "0"}, **PRECOG)
        assert resp.status_code == 422
        assert set(resp.json()["errors"]) == {"agree"}

    def test_file_validation_errors(self, client):
        resp = client.post("/upload/", {"name": "Ann", "avatar": big(), "agree": "1"}, **only("avatar"))
        assert resp.status_code == 422
        assert resp.json()["errors"] == {"avatar": ["Avatar too large."]}

    def test_invalid_choice_in_bracket_array(self, client):
        resp = client.post("/upload/", {"tags[0]": "a", "tags[1]": "zzz"}, **only("tags"))
        assert resp.status_code == 422
        assert set(resp.json()["errors"]) == {"tags"}

    def test_plain_html_form_unchanged(self, client):
        # A normal browser form: checkbox sends "on", repeated keys for multi-select.
        resp = client.post("/upload/", {
            "name": "Ann", "avatar": small(), "agree": "on", "tags": ["a", "c"],
        }, **PRECOG)
        assert resp.status_code == 204


# --- DRF -------------------------------------------------------------------


@pytest.mark.django_db
class TestDRFMultipart:
    def payload(self, **overrides):
        data = {
            "name": "Ann", "avatar": small(), "agree": "1",
            "address[city]": "Paris", "address[zip]": "75001",
            "tags[0]": "ok", "tags[1]": "fine",
        }
        data.update(overrides)
        return data

    def test_valid_nested_multipart(self, client):
        resp = client.post("/api/upload/", self.payload(), **PRECOG)
        assert resp.status_code == 204, resp.content
        assert SIDE_EFFECTS == []

    def test_nested_errors_use_dot_paths(self, client):
        resp = client.post("/api/upload/", self.payload(**{"address[zip]": "abc", "tags[1]": "toolong"}), **PRECOG)
        assert resp.status_code == 422
        assert set(resp.json()["errors"]) == {"address.zip", "tags.1"}

    def test_validate_only_nested(self, client):
        resp = client.post("/api/upload/", {"address[city]": "", "address[zip]": "75001"}, **only("address.zip"))
        assert resp.status_code == 204

    def test_real_submit_sees_the_same_data(self, client):
        resp = client.post("/api/upload/", self.payload(**{"docs[0]": small("d1.txt"), "docs[1]": small("d2.txt")}))
        assert resp.status_code == 201, resp.content
        assert resp.json() == {
            "city": "Paris", "tags": ["ok", "fine"], "agree": True,
            "avatar": "a.png", "docs": ["d1.txt", "d2.txt"],
        }
        assert SIDE_EFFECTS == ["upload"]

    def test_false_boolean(self, client):
        resp = client.post("/api/upload/", self.payload(agree="0"))
        assert resp.status_code == 201
        assert resp.json()["agree"] is False
