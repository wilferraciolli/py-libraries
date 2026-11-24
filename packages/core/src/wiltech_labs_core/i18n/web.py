"""The request's language, and validation errors in it."""

from typing import Any, Optional

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from wiltech_labs_core.i18n.text import _language, current_language, negotiate_language
from wiltech_labs_core.i18n.validation import validation_message


class LanguageMiddleware:
    """Pure ASGI middleware: each HTTP request is served in the language its `Accept-Language`
    header asks for, of those with a catalogue (`current_language()`, `t()`); the default without
    one. It answers `Content-Language` with the language used. Being plain ASGI, not
    `BaseHTTPMiddleware`, the language reaches the route, its dependencies and the error handlers."""

    def __init__(self, app: Any, supported: Optional[tuple[str, ...]] = None) -> None:
        self.app = app
        self.supported = supported

    async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        header: Optional[str] = None
        for name, value in scope.get("headers", []):
            if name == b"accept-language":
                header = value.decode("latin-1")
                break
        language = negotiate_language(header, self.supported)
        token = _language.set(language)

        async def send_with_language(message: dict) -> None:
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                if not any(name.lower() == b"content-language" for name, _ in headers):
                    headers.append((b"content-language", language.encode("latin-1")))
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_with_language)
        finally:
            _language.reset(token)


async def handle_validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
    """FastAPI's 422 `{"detail": [...]}`, each `msg` in the request's language."""
    language = current_language()
    raw = exc.errors()
    # The message is worked out before encoding: a validator's exception in `ctx` encodes as {}.
    messages = [validation_message(error, language) for error in raw]
    errors = jsonable_encoder(raw)
    for error, message in zip(errors, messages):
        error["msg"] = message
    return JSONResponse(status_code=422, content={"detail": errors})


def register_translations(app: FastAPI, supported: Optional[tuple[str, ...]] = None) -> None:
    """Serves each request in its `Accept-Language` (`LanguageMiddleware`) and answers validation
    errors in it. Add the catalogues (`add_translations`) before the first request."""
    app.add_middleware(LanguageMiddleware, supported=supported)
    app.add_exception_handler(RequestValidationError, handle_validation_error)
