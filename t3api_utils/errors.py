"""Exceptions raised by t3api-utils.

Every exception the library raises on purpose derives from :class:`T3Error`.
HTTP failures raise an :class:`APIError` subclass that keeps the response; a
request that got no response at all raises :class:`NetworkError`.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

import httpx2

from t3api_utils import _deprecation
from t3api_utils._http import IDEMPOTENT_METHODS, PRE_SEND_ERRORS, redact_url

__all__ = [
    "T3Error",
    "AuthRequired",
    "NotInteractive",
    "SpecError",
    "UnknownEndpoint",
    "UnknownLicense",
    "NetworkError",
    "APIError",
    "AuthError",
    "NotFound",
    "ValidationError",
    "SmartListResolveError",
    "RateLimited",
    "ServerError",
    "error_from_response",
]

_MAX_BODY_TEXT = 500
_UNRESOLVED_CODES = frozenset({"SMART_LIST_UNRESOLVED_ENTRIES", "TAG_LIST_UNRESOLVED_ENTRIES"})


class T3Error(Exception):
    """Base class for every error t3api-utils raises."""


class AuthRequired(T3Error):
    """No credential was found and there is no terminal to ask for one."""


class NotInteractive(T3Error):
    """A prompt or picker was called without a terminal."""


class SpecError(T3Error):
    """The call doesn't fit the endpoint as the OpenAPI spec describes it."""


class UnknownEndpoint(SpecError):
    """An endpoint ID or path isn't in the OpenAPI spec."""

    def __init__(self, name: str, suggestions: list[str] | None = None) -> None:
        self.name = name
        self.suggestions = list(suggestions or [])
        message = f"{name!r} is not in the T3 OpenAPI spec."
        if self.suggestions:
            message += " Close matches: " + ", ".join(self.suggestions) + "."
        message += (
            " Search with client.spec.find(...) or `t3api endpoints`. Routes missing "
            "from the published spec can be reached with client.http."
        )
        super().__init__(message)


_MAX_LICENSES_SHOWN = 10
MAYBE_SENT = "The request may have gone through: check before sending it again."


class UnknownLicense(T3Error):
    """A call named a license number this login doesn't have.

    The login's licenses come from ``GET /v2/licenses``. The check runs before
    anything is sent.

    Attributes:
        license: The license number that was given.
        known: The license numbers this login can use, sorted.
    """

    def __init__(self, license: str, known: Iterable[str], *, sandbox: bool = False) -> None:
        self.license = license
        self.known = sorted(known)
        shown = ", ".join(self.known[:_MAX_LICENSES_SHOWN])
        if len(self.known) > _MAX_LICENSES_SHOWN:
            shown += f" and {len(self.known) - _MAX_LICENSES_SHOWN} more"
        message = f"{license} isn't one of the licenses this login can use: {shown}."
        if sandbox:
            message += " The sandbox has its own licenses, separate from production ones."
        super().__init__(message)


class NetworkError(T3Error):
    """A request got no response: a timeout, a refused or dropped connection.

    Raised once retries are used up. The original ``httpx2`` exception is
    ``__cause__``. Only requests made through the client's methods raise this;
    ``client.http`` raises ``httpx2`` errors as they are.

    Attributes:
        method: The request method.
        url: The request URL, with any secret key masked.
        reason: The underlying failure, such as ``ReadTimeout: timed out``.
        maybe_sent: False when the connection failed before the request went
            out, so nothing was sent. True otherwise: a write may have taken
            effect even though no response came back.
    """

    def __init__(self, message: str, *, method: str, url: str, reason: str, maybe_sent: bool) -> None:
        self.method = method
        self.url = url
        self.reason = reason
        self.maybe_sent = maybe_sent
        super().__init__(message)


def network_error(exc: httpx2.RequestError, method: str, url: str) -> NetworkError:
    """Build a :class:`NetworkError` for a request that failed without a response."""
    try:
        full = str(exc.request.url)
    except RuntimeError:  # an error raised without its request
        full = url
    path = httpx2.URL(full).path
    detail = str(exc).strip()
    reason = f"{type(exc).__name__}: {detail}" if detail else type(exc).__name__
    method = method.upper()
    maybe_sent = not isinstance(exc, PRE_SEND_ERRORS)
    message = f"{method} {redact_url(path)} got no response ({reason})."
    if not maybe_sent:
        message += " Nothing was sent."
    elif method not in IDEMPOTENT_METHODS:
        message += " " + MAYBE_SENT
    return NetworkError(message, method=method, url=redact_url(full), reason=reason, maybe_sent=maybe_sent)


class APIError(T3Error):
    """The T3 API answered with a non-2xx status.

    Attributes:
        status_code: The HTTP status code.
        response: The full ``httpx2.Response``.
        method: The request method.
        url: The request URL, with any secret key masked.
        detail: The server's explanation, from a problem+json or error body.
        errors: Per-item errors from a problem+json body, if any.
        code: The server's machine-readable error code, if any.
        hint: What to do about it, when the library knows.
    """

    def __init__(
        self,
        message: str,
        *,
        response: httpx2.Response,
        detail: str | None = None,
        errors: list[Any] | None = None,
        code: str | None = None,
        hint: str | None = None,
    ) -> None:
        self.response = response
        self.status_code = response.status_code
        self.method = response.request.method
        self.url = _safe_url(response.request.url)
        self.detail = detail
        self.errors = list(errors or [])
        self.code = code
        self.hint = hint
        full = message if hint is None else f"{message}\n{hint}"
        super().__init__(full)


class AuthError(APIError):
    """401 or 403: the credential was rejected or lacks access."""


class NotFound(APIError):
    """404."""


class ValidationError(APIError):
    """400 or 422: the server rejected the request as invalid."""


class SmartListResolveError(ValidationError):
    """A Smart List didn't resolve: some handles matched zero or several objects.

    ``errors`` holds one dict per failing handle, with ``handle``, ``reason``
    (``NOT_FOUND`` or ``AMBIGUOUS``) and ``matchCount``. ``code`` is
    ``SMART_LIST_UNRESOLVED_ENTRIES``, or ``TAG_LIST_UNRESOLVED_ENTRIES`` when
    the call used a deprecated tag list name (``client.tag_lists`` or
    ``tag_list=``).

    Two things raise it:

    - ``client.smart_lists.resolve()``, once it has read every page. The
      server answers each page with a 200 and gives each entry a status, so
      ``status_code`` is 200, ``response`` is the last page's, and ``errors``
      lists every failing handle.
    - A report with ``smart_list=`` (``smartListId``), which the server
      rejects with a 422 listing the first 1,000 failing handles.

    ``TagListResolveError`` is its deprecated 2.2 name, and still catches it.
    """


class RateLimited(APIError):
    """429, still rate limited after retries."""


class ServerError(APIError):
    """5xx."""


def _safe_url(url: httpx2.URL) -> str:
    return redact_url(str(url))


def _parse_body(response: httpx2.Response) -> tuple[str | None, list[Any], str | None]:
    """Return (detail, errors, code) from an error body, as best it can."""
    try:
        body = response.json()
    except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
        text = response.text.strip()
        if len(text) > _MAX_BODY_TEXT:
            text = text[:_MAX_BODY_TEXT] + "…"
        return (text or None), [], None

    if not isinstance(body, dict):
        return json.dumps(body)[:_MAX_BODY_TEXT], [], None

    errors = body.get("errors")
    error_list = errors if isinstance(errors, list) else []
    code = body.get("code") if isinstance(body.get("code"), str) else None

    # application/problem+json: title, detail, errors, code
    detail = body.get("detail") or body.get("title")
    # T3's older error shape: {"error": {"type": ..., "message": ...}}
    nested = body.get("error")
    if not detail and isinstance(nested, dict):
        detail = nested.get("message") or nested.get("type")
        if code is None and isinstance(nested.get("code"), str):
            code = nested["code"]
    if not detail and isinstance(nested, str):
        detail = nested
    if not detail:
        detail = body.get("message")
    if not detail:
        detail = json.dumps(body)[:_MAX_BODY_TEXT]
    return str(detail), error_list, code


def _auth_hint(status: int, code: str | None, credential_kind: str | None) -> str | None:
    if status == 403:
        return (
            "The credential is valid but doesn't have access to this. Check the "
            "license number and the account's permissions."
        )
    if credential_kind == "secret_key":
        if code == "METRC_LOGIN_FAILURE":
            return (
                "The Metrc credentials behind this secret key have changed. Update the "
                "key with `t3api keys rotate` (the key value stays the same)."
            )
        return (
            "The secret key was rejected: it was deleted or disabled, or the Metrc "
            "credentials behind it changed. Run `t3api keys rotate`, or `t3api login` "
            "to save a new one."
        )
    if credential_kind == "jwt":
        return "The JWT has expired or is invalid (JWTs last 24 hours). Run `t3api login`."
    return "Run `t3api login` to save a credential, or set T3_SECRET_KEY."


def error_from_response(
    response: httpx2.Response, *, credential_kind: str | None = None
) -> APIError:
    """Build the right :class:`APIError` subclass for a non-2xx response.

    The response body must already be read.
    """
    status = response.status_code
    detail, errors, code = _parse_body(response)
    reason = response.reason_phrase or ""
    path = redact_url(response.request.url.path)
    message = f"{status} {reason} from {response.request.method} {path}".replace("  ", " ")
    if detail:
        message += f": {detail}"

    cls: type[APIError]
    hint: str | None = None
    if status in (401, 403):
        cls = AuthError
        hint = _auth_hint(status, code, credential_kind)
    elif status == 404:
        cls = NotFound
    elif status == 422 and code in _UNRESOLVED_CODES:
        cls = SmartListResolveError
    elif status in (400, 422):
        cls = ValidationError
    elif status == 429:
        cls = RateLimited
        hint = "Still rate limited after retries. Lower rate_limit= or concurrency= on connect()."
    elif status >= 500:
        cls = ServerError
    else:
        cls = APIError
    return cls(message, response=response, detail=detail, errors=errors, code=code, hint=hint)


if TYPE_CHECKING:
    TagListResolveError = SmartListResolveError

_RENAMED = {"TagListResolveError": (f"{__name__}.SmartListResolveError", SmartListResolveError)}


def __getattr__(name: str) -> Any:
    return _deprecation.renamed_attribute(__name__, name, _RENAMED)
