# Changelog

## 0.1.2

### Fixed

- Multipart requests from the JS clients now validate correctly. When data contains files, the clients encode structure PHP-style (`address[city]`, `tags[0]`) and booleans as `"1"`/`"0"`. Before, nested DRF fields and lists came through as missing, and a `false` checkbox in a Django form was read as **true**.

### Added

- `NestedMultiPartParser` for DRF. `PrecognitionMixin` uses it automatically; opt out with `precognition_nested_multipart = False`.
- `form_data(request, form_class)` returns `(data, files)` decoded for any client encoding.
- Formset support: `formset_data()`, `combine(form, **formsets)`, and `PrecognitionFormMixin.get_precognition_formsets()`. Row errors are reported as `items.0.qty`.

## 0.1.1

### Fixed

- `@precognitive` now supports `async def` views. Before, wrapping an async view crashed on every non-precognitive request, and Django saw the view as sync.

### Added

- `aprecognition_response()`, the async version of `precognition_response()`.
- `get_form` passed to `@precognitive` can be `async` when the view is.
- `PrecognitionMiddleware` is async-capable, so it no longer forces a sync/async switch under ASGI.

## 0.1.0

First release: Precognition support for Django Forms (`PrecognitionFormMixin`, `@precognitive`, `precognition_response()`) and DRF (`PrecognitionMixin`), plus `PrecognitionMiddleware`. Tested against the official `laravel-precognition` 2.1.1 client.
