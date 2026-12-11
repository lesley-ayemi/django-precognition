import json

import pytest

from django_precognition import combine, formset_data
from tests.testapp.views import SIDE_EFFECTS, ItemFormSet, OrderForm

PRECOG = {"HTTP_PRECOGNITION": "true"}


@pytest.fixture(autouse=True)
def _reset():
    SIDE_EFFECTS.clear()


def post(client, url, data, **extra):
    return client.post(url, json.dumps(data), content_type="application/json", **extra)


def test_formset_data():
    assert formset_data([{"qty": 1}, {"qty": 2}], "items", initial=1) == {
        "items-TOTAL_FORMS": "2", "items-INITIAL_FORMS": "1",
        "items-0-qty": 1, "items-1-qty": 2,
    }
    assert formset_data(None, "items")["items-TOTAL_FORMS"] == "0"


def test_combine_validates_every_part():
    form = OrderForm({})
    formset = ItemFormSet(formset_data([{"name": "", "qty": 99}], "items"), prefix="items")
    validator = combine(form, items=formset)
    assert validator.is_valid() is False
    assert set(validator.errors) == {"customer", "items"}


@pytest.mark.parametrize("url", ["/orders/", "/orders-fbv/"])
class TestFormsets:
    def test_valid(self, client, url):
        data = {"customer": "Ann", "items": [{"name": "Pen", "qty": 2}]}
        resp = post(client, url, data, **PRECOG)
        assert resp.status_code == 204
        assert SIDE_EFFECTS == []

    def test_row_errors_use_dot_paths(self, client, url):
        data = {"customer": "Ann", "items": [{"name": "Pen", "qty": 2}, {"name": "", "qty": 99}]}
        resp = post(client, url, data, **PRECOG)
        assert resp.status_code == 422
        assert set(resp.json()["errors"]) == {"items.1.name", "items.1.qty"}

    def test_formset_wide_errors(self, client, url):
        resp = post(client, url, {"customer": "Ann", "items": []}, **PRECOG)
        assert resp.status_code == 422
        assert list(resp.json()["errors"]) == ["items"]

    def test_validate_only_one_row_field(self, client, url):
        data = {"customer": "", "items": [{"name": "", "qty": 99}]}
        resp = post(client, url, data, **{**PRECOG, "HTTP_PRECOGNITION_VALIDATE_ONLY": "items.0.qty"})
        assert resp.status_code == 422
        assert set(resp.json()["errors"]) == {"items.0.qty"}

    def test_form_invalid_and_formset_invalid_both_reported(self, client, url):
        resp = post(client, url, {"items": [{"name": "Pen", "qty": 99}]}, **PRECOG)
        assert set(resp.json()["errors"]) == {"customer", "items.0.qty"}
