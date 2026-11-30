"""NetworkError: a request that gets no response, after retries, raises a T3Error."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx2
import pytest

import t3api_utils as t3
from t3api_utils import _api
from t3api_utils.auth.credentials import SecretKeyAuth
from t3api_utils.client import T3Client
from t3api_utils.errors import NetworkError, T3Error, network_error
from tests.conftest import Router

DISCONTINUE = "/v2/items/discontinue"
MANIFEST = "/v2/transfers/manifest"


def make_client(router: Router) -> T3Client:
    return T3Client(auth=SecretKeyAuth("k"), transport=router.transport, spec="bundled", rate_limit=None)


@pytest.fixture
def client(router: Router) -> Iterator[T3Client]:
    c = make_client(router)
    yield c
    c.close()


def raising(error: type[httpx2.RequestError], message: str = "boom") -> Any:
    def handler(request: httpx2.Request) -> httpx2.Response:
        raise error(message, request=request)

    return handler


def test_get_that_times_out_on_every_attempt(client: T3Client, router: Router) -> None:
    router.add("GET", "/v2/items", handler=raising(httpx2.ReadTimeout, "timed out"))
    with pytest.raises(NetworkError) as info:
        client.collect("METRC_ACTIVE_ITEMS", license="LIC-1")
    exc = info.value
    assert isinstance(exc, T3Error)
    assert isinstance(exc.__cause__, httpx2.ReadTimeout)
    assert str(exc) == "GET /v2/items got no response (ReadTimeout: timed out)."
    assert exc.method == "GET"
    assert exc.url.startswith("https://api.trackandtrace.tools/v2/items?")
    assert exc.maybe_sent is True
    assert len(router.calls) == 3  # retried, then wrapped


def test_post_read_timeout_may_have_gone_through(client: T3Client, router: Router) -> None:
    router.add("POST", DISCONTINUE, handler=raising(httpx2.ReadTimeout, "timed out"))
    with pytest.raises(NetworkError) as info:
        client.post(DISCONTINUE, license="LIC-1", json=[{"id": 1}], submit=True)
    assert str(info.value) == (
        "POST /v2/items/discontinue got no response (ReadTimeout: timed out). "
        "The request may have gone through: check before sending it again."
    )
    assert info.value.maybe_sent is True
    assert len(router.calls) == 1  # a write is never retried after it was sent


def test_connect_error_says_nothing_was_sent(client: T3Client, router: Router) -> None:
    router.add("POST", DISCONTINUE, handler=raising(httpx2.ConnectError, "connection refused"))
    with pytest.raises(NetworkError) as info:
        client.post(DISCONTINUE, license="LIC-1", json=[{"id": 1}], submit=True)
    assert str(info.value) == (
        "POST /v2/items/discontinue got no response (ConnectError: connection refused). Nothing was sent."
    )
    assert info.value.maybe_sent is False
    assert len(router.calls) == 3  # pre-send failures are safe to retry


def test_get_connect_error_also_says_nothing_was_sent(client: T3Client, router: Router) -> None:
    router.add("GET", "/v2/auth/whoami", handler=raising(httpx2.ConnectError, "offline"))
    with pytest.raises(NetworkError, match=r"Nothing was sent\.$"):
        client.whoami()


def test_other_request_errors_are_wrapped(client: T3Client, router: Router) -> None:
    router.add("GET", "/v2/auth/whoami", handler=raising(httpx2.TooManyRedirects, "too many"))
    with pytest.raises(NetworkError) as info:
        client.whoami()
    assert isinstance(info.value.__cause__, httpx2.TooManyRedirects)


def test_secret_key_in_the_url_is_masked(router: Router) -> None:
    router.add("DELETE", "/v2/auth/secretkey/{key}", handler=raising(httpx2.ReadTimeout, "timed out"))
    with httpx2.Client(base_url="https://api.test", transport=router.transport) as http:
        with pytest.raises(NetworkError) as info:
            _api.send(http, "delete", "/v2/auth/secretkey/sk-SECRET-1")
    assert "sk-SECRET-1" not in str(info.value)
    assert "sk-SECRET-1" not in info.value.url
    assert str(info.value).startswith("DELETE /v2/auth/secretkey/*** got no response")


def test_client_http_stays_raw(client: T3Client, router: Router) -> None:
    router.add("GET", "/v2/anything", handler=raising(httpx2.ReadTimeout, "timed out"))
    with pytest.raises(httpx2.ReadTimeout):
        client.http.get("/v2/anything")


# --------------------------------------------------------------------------- download


class BrokenStream(httpx2.SyncByteStream):
    """Sends part of a body, then the connection drops."""

    def __iter__(self) -> Iterator[bytes]:
        yield b"%PDF-1.7 part"
        raise httpx2.ReadError("connection dropped")


def test_download_failing_mid_stream_leaves_no_file(client: T3Client, router: Router, tmp_path: Path) -> None:
    router.add(
        "GET",
        MANIFEST,
        handler=lambda request: httpx2.Response(
            200, headers={"content-type": "application/pdf"}, stream=BrokenStream()
        ),
    )
    target = tmp_path / "manifests" / "1.pdf"
    with pytest.raises(NetworkError) as info:
        client.download(MANIFEST, target, license="LIC-1", params={"manifestNumber": "1"})
    assert isinstance(info.value.__cause__, httpx2.ReadError)
    assert str(info.value) == "GET /v2/transfers/manifest got no response (ReadError: connection dropped)."
    assert list(target.parent.iterdir()) == []


def test_download_that_cannot_connect(client: T3Client, router: Router, tmp_path: Path) -> None:
    router.add("GET", MANIFEST, handler=raising(httpx2.ConnectError, "offline"))
    target = tmp_path / "1.pdf"
    with pytest.raises(NetworkError, match="Nothing was sent"):
        client.download(MANIFEST, target, license="LIC-1", params={"manifestNumber": "1"})
    assert not target.exists()


# --------------------------------------------------------------------------- network_error()


def test_network_error_without_a_request_uses_the_given_url() -> None:
    exc = network_error(httpx2.ReadTimeout("timed out"), "get", "/v2/items")
    assert str(exc) == "GET /v2/items got no response (ReadTimeout: timed out)."
    assert exc.url == "/v2/items"


def test_network_error_without_a_message_names_the_type() -> None:
    exc = network_error(httpx2.PoolTimeout(""), "PUT", "/v2/items")
    assert str(exc) == "PUT /v2/items got no response (PoolTimeout). Nothing was sent."


def test_network_error_is_exported() -> None:
    assert t3.NetworkError is NetworkError
    assert "NetworkError" in t3.__all__
