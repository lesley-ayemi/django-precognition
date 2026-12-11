# Changelog

## 0.1.1

### Fixed

- `@precognitive` now supports `async def` views. Before, wrapping an async view crashed on every non-precognitive request, and Django saw the view as sync.

### Added

- `aprecognition_response()`, the async version of `precognition_response()`.
- `get_form` passed to `@precognitive` can be `async` when the view is.
- `PrecognitionMiddleware` is async-capable, so it no longer forces a sync/async switch under ASGI.

## 0.1.0

First release: Precognition support for Django Forms (`PrecognitionFormMixin`, `@precognitive`, `precognition_response()`) and DRF (`PrecognitionMixin`), plus `PrecognitionMiddleware`. Tested against the official `laravel-precognition` 2.1.1 client.
