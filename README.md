# django-precognition

[Laravel Precognition](https://laravel.com/docs/12.x/precognition) for Django Forms and Django REST Framework.

The frontend sends a request to your **real endpoint** with `Precognition: true`. The server runs the **real form or serializer validation**, skips the view body, and replies:

| Outcome | Response |
|---|---|
| Invalid | `422` `{"message": "...", "errors": {"field": ["msg"]}}` |
| Valid | `204` with `Precognition-Success: true` |

Nothing is saved: `form_valid()`, `form.save()`, `perform_create()` and `serializer.save()` never run. Because it speaks the wire protocol, the official `laravel-precognition` clients (Vue, React, Alpine, and Inertia 2.3+ `useForm`) work with it unchanged.

## Install

```bash
pip install django-precognition          # Django Forms
pip install "django-precognition[drf]"   # + Django REST Framework
```

```python
MIDDLEWARE = [
    # ... (after corsheaders.middleware.CorsMiddleware, if you use it)
    "django_precognition.middleware.PrecognitionMiddleware",
]
```

The middleware is optional but recommended. It adds `Precognition: true` and `Vary: Precognition`, exposes the headers for CORS, and **guards views that lack Precognition support**: a precognitive request to such a view gets a 204 and the view does not run. That matches Laravel's behaviour. Set `PRECOGNITION_GUARD_UNHANDLED_VIEWS = False` to turn the guard off.

## Django Forms

### Class-based views

```python
from django_precognition import PrecognitionFormMixin

class PostCreate(PrecognitionFormMixin, CreateView):
    model = Post
    form_class = PostForm
```

Works with `FormView`, `CreateView` and `UpdateView`. `UpdateView` validates against the existing object, so unique checks behave correctly. JSON request bodies are decoded automatically.

### Function views

```python
from django_precognition import precognitive

@precognitive(form_class=PostForm)
def create_post(request):
    ...  # never called for precognitive requests

@precognitive(get_form=lambda request, pk: PostForm(
    request.POST, instance=get_object_or_404(Post, pk=pk)))
def edit_post(request, pk):
    ...
```

### Explicit call (inertia-rails style)

```python
from django_precognition import precognition_response, precognitive

@precognitive  # tells the middleware this view handles Precognition itself
def create_post(request):
    form = PostForm(request.POST)
    if response := precognition_response(request, form):
        return response
    ...
```

`precognition_response()` accepts anything with `is_valid()` and `.errors`, including DRF serializers.

### Async views

`@precognitive` also works on `async def` views. Validation runs through `sync_to_async`, since it can query the database. `get_form` can be async too:

```python
async def get_post_form(request, pk):
    return PostForm(request.POST, instance=await Post.objects.aget(pk=pk))

@precognitive(get_form=get_post_form)
async def edit_post(request, pk):
    ...
```

With the explicit style, use `await aprecognition_response(request, form)`. `PrecognitionMiddleware` supports both sync and async, so it runs under ASGI without an extra sync/async switch.

## Django REST Framework

```python
from django_precognition.rest_framework import PrecognitionMixin

class PostViewSet(PrecognitionMixin, viewsets.ModelViewSet):
    queryset = Post.objects.all()
    serializer_class = PostSerializer
```

* Authentication, permissions and throttling run **before** validation, the way Laravel's route middleware does. An unauthorised precognitive request still gets 401/403.
* `PUT`/`PATCH` on detail routes validate against `get_object()`. `PATCH` validates partially.
* For a plain `APIView`, set `precognition_serializer_class` or override `get_precognition_serializer()`.

This also gives DRF a standard validate-only mode, which it doesn't have built in.

## Formsets

The client sends rows as a list (`items: [{name, qty}, …]`) and expects errors keyed `items.0.qty`. `formset_data()` turns the list into formset input, including the management form. To validate formsets with the form, return them from `get_precognition_formsets()`:

```python
from django_precognition import PrecognitionFormMixin, formset_data, request_data

class OrderCreate(PrecognitionFormMixin, CreateView):
    form_class = OrderForm

    def get_precognition_formsets(self, form):
        items = request_data(self.request).get("items", [])
        return {"items": ItemFormSet(formset_data(items, "items"), prefix="items")}
```

In function views, `combine(form, items=formset)` validates them as one unit and works with `precognition_response()`. Errors that apply to the whole formset, such as `validate_min`, appear under `items`. For model formsets, pass `initial=` the number of leading rows that are existing objects.

## File uploads

When the data contains files, the JS clients send `multipart/form-data` instead of JSON. They encode structure PHP-style (`address[city]`, `tags[0]`) and send booleans as `"1"`/`"0"`. django-precognition decodes this, so a multipart request validates the same way as a JSON one:

* **Forms:** `tags[0]`, `tags[1]` become a repeated `tags` key, which is what `MultipleChoiceField` and multi-file fields read. `"0"`/`"1"` on `BooleanField`s become false/true; Django's checkbox widget would otherwise read `"0"` as **true**. Use `form_data(request, FormClass)` to get the same decoding in a custom `get_form`.
* **DRF:** `PrecognitionMixin` swaps DRF's `MultiPartParser` for `NestedMultiPartParser`, which rebuilds nested dicts and lists and puts uploaded files at their paths. This applies to the real submit too, so validation and save see the same data. For bracket-encoded requests the files are in `request.data`, and `request.FILES` is empty. Set `precognition_nested_multipart = False` to opt out, or add `NestedMultiPartParser` to `parser_classes` on views that don't use the mixin.

File validation is off in the client by default. Call `form.validateFiles()` to turn it on.

## Protocol details

* **`Precognition-Validate-Only: title,address.city`**: validation still runs in full, but only errors for the listed fields (and their nested children) are reported. If none of them have errors, the response is 204. A `*` segment matches any one segment (`items.*.qty`). A header that is present but empty reports no errors, as in Laravel.
* **Nested errors** are flattened to dot notation (`address.city`, `items.1.qty`), which is how the JS clients name fields.
* **Non-field errors** appear under `__all__` (Forms) or `non_field_errors` (DRF).
* **Error message**: Laravel-style `"<first error> (and N more errors)"`. Override with `PRECOGNITION_ERROR_MESSAGE`.

## CORS

When the frontend is on another origin, with `django-cors-headers`:

```python
from corsheaders.defaults import default_headers
from django_precognition import ALLOWED_REQUEST_HEADERS, EXPOSED_HEADERS

CORS_ALLOW_HEADERS = (*default_headers, *ALLOWED_REQUEST_HEADERS)
CORS_EXPOSE_HEADERS = list(EXPOSED_HEADERS)
```

## Frontend example (Vue)

```js
import { useForm } from 'laravel-precognition-vue';

const form = useForm('post', '/api/posts/', { title: '', body: '' });
// <input v-model="form.title" @change="form.validate('title')">
// <span v-if="form.invalid('title')">{{ form.errors.title }}</span>
```

With Django's CSRF protection, point the client at Django's cookie and header names:

```js
import { client } from 'laravel-precognition';
client.withXsrfCookieName('csrftoken').withXsrfHeaderName('X-CSRFToken');
```

## Development

```bash
python -m venv .venv && .venv/bin/pip install -e ".[test]"
.venv/bin/pytest
```

### Conformance with the official client

`tests/test_conformance.py` starts a live Django server and runs it against the official `laravel-precognition` client (pinned in `tests/conformance/package.json`). It covers the raw client and the `createValidator` flow that `useForm` is built on. It needs Node 18+ and is skipped until you install the client:

```bash
npm install --prefix tests/conformance
```
