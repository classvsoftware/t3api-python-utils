"""The license check: a license number the login doesn't have raises before anything is sent."""

from __future__ import annotations

import logging
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import httpx2
import pytest

import t3api_utils as t3
from t3api_utils.auth.credentials import SecretKeyAuth
from t3api_utils.client import T3Client
from t3api_utils.errors import NetworkError, T3Error, UnknownLicense
from tests.conftest import Router, cursor_paginated, paginated

pytestmark = pytest.mark.license_check

LICENSES = [
    {"licenseNumber": "LIC-00001", "licenseName": "One"},
    {"licenseNumber": "LIC-00003", "licenseName": "Three"},
]
SANDBOX_LICENSES = [{"licenseNumber": "SF-SBX-1-101"}, {"licenseNumber": "SF-SBX-2-101"}]
DISCONTINUE = "/v2/items/discontinue"
MANIFEST = "/v2/transfers/manifest"


def make_client(router: Router, **kwargs: Any) -> T3Client:
    options: dict[str, Any] = {
        "auth": SecretKeyAuth("test-secret-key"),
        "transport": router.transport,
        "spec": "bundled",
        "rate_limit": None,
    }
    options.update(kwargs)
    return T3Client(**options)


@pytest.fixture
def api(router: Router) -> Router:
    router.add("GET", "/v2/licenses", json=LICENSES)
    router.add("GET", "/v2/items", handler=paginated([{"id": 1}]))
    router.add("POST", DISCONTINUE, json={"message": "Dry run"})
    router.add("GET", MANIFEST, content=b"%PDF", headers={"content-type": "application/pdf"})
    router.add("GET", "/v2/items/report", content=b"a,b\n", headers={"content-type": "text/csv"})
    router.add("GET", "/v2/smart-lists", handler=cursor_paginated([]))
    router.add("POST", "/v2/smart-lists", json={"id": "sl-1", "name": "x"})
    router.add("GET", "/v2/saved-reports", handler=paginated([]))
    return router


@pytest.fixture
def prod(api: Router) -> Iterator[T3Client]:
    c = make_client(api)
    yield c
    c.close()


def data_calls(router: Router) -> list[str]:
    """Every request other than the license list."""
    return [f"{r.method} {r.url.path}" for r in router.calls if r.url.path != "/v2/licenses"]


# --------------------------------------------------------------------------- what raises


def test_unknown_license_on_collect_raises_before_sending(prod: T3Client, api: Router) -> None:
    with pytest.raises(UnknownLicense) as info:
        prod.collect("METRC_ACTIVE_ITEMS", license="LIC-00002")
    assert str(info.value) == "LIC-00002 isn't one of the licenses this login can use: LIC-00001, LIC-00003."
    assert info.value.license == "LIC-00002"
    assert info.value.known == ["LIC-00001", "LIC-00003"]
    assert isinstance(info.value, T3Error)
    assert len(api.requests("GET", "/v2/licenses")) == 1
    assert data_calls(api) == []


def test_unknown_license_on_iter_rows(prod: T3Client, api: Router) -> None:
    rows = prod.iter_rows("METRC_ACTIVE_ITEMS", license="LIC-00002")
    with pytest.raises(UnknownLicense):
        next(rows)
    assert data_calls(api) == []


def test_unknown_license_on_get_and_post(prod: T3Client, api: Router) -> None:
    with pytest.raises(UnknownLicense):
        prod.get("METRC_ACTIVE_ITEMS", license="LIC-00002")
    with pytest.raises(UnknownLicense):
        prod.post(DISCONTINUE, license="LIC-00002", json=[{"id": 1}], submit=True)
    assert data_calls(api) == []


def test_unknown_license_on_a_bulk_dry_run(prod: T3Client, api: Router, tmp_path: Path) -> None:
    log = tmp_path / "results.csv"
    with pytest.raises(UnknownLicense):
        prod.bulk(DISCONTINUE, [{"id": 1}, {"id": 2}], license="LIC-00002", log_to=log)
    assert data_calls(api) == []
    assert not log.exists()  # nothing ran, so there is nothing to record


def test_unknown_default_license_on_bulk(api: Router) -> None:
    with make_client(api, license="LIC-00009") as c, pytest.raises(UnknownLicense, match="LIC-00009"):
        c.bulk(DISCONTINUE, [{"id": 1}])
    assert data_calls(api) == []


def test_unknown_license_on_download(prod: T3Client, api: Router, tmp_path: Path) -> None:
    target = tmp_path / "m.pdf"
    with pytest.raises(UnknownLicense):
        prod.download(MANIFEST, target, license="LIC-00002", params={"manifestNumber": "1"})
    assert data_calls(api) == []
    assert not target.exists()


def test_unknown_license_on_report_and_report_url(prod: T3Client, api: Router) -> None:
    with pytest.raises(UnknownLicense):
        prod.report("ITEMS_REPORT", licenses="LIC-00002")
    with pytest.raises(UnknownLicense):
        prod.report_url("ITEMS_REPORT", licenses="LIC-00002")
    assert data_calls(api) == []


def test_unknown_license_on_smart_lists(prod: T3Client, api: Router) -> None:
    with pytest.raises(UnknownLicense):
        prod.smart_lists.list(license="LIC-00002")
    with pytest.raises(UnknownLicense):
        prod.smart_lists.create("Batch", license="LIC-00002", handles=["A"])
    assert data_calls(api) == []


def test_a_list_with_one_unknown_license_names_it(prod: T3Client, api: Router) -> None:
    with pytest.raises(UnknownLicense) as info:
        prod.collect("METRC_ACTIVE_ITEMS", license=["LIC-00001", "LIC-00002"])
    assert info.value.license == "LIC-00002"
    with pytest.raises(UnknownLicense, match="^LIC-00004 isn't"):
        prod.report("ITEMS_REPORT", licenses=["LIC-00001", "LIC-00004"])
    assert data_calls(api) == []


def test_license_numbers_are_case_sensitive(prod: T3Client) -> None:
    with pytest.raises(UnknownLicense):
        prod.collect("METRC_ACTIVE_ITEMS", license="lic-00001")


# --------------------------------------------------------------------------- what passes


def test_known_licenses_pass(prod: T3Client, api: Router, tmp_path: Path) -> None:
    assert prod.collect("METRC_ACTIVE_ITEMS", license="LIC-00001") == [{"id": 1}]
    assert len(prod.collect("METRC_ACTIVE_ITEMS", license=["LIC-00001", "LIC-00003"])) == 2
    assert list(prod.iter_rows("METRC_ACTIVE_ITEMS", license="LIC-00003")) == [{"id": 1}]
    assert prod.bulk(DISCONTINUE, [{"id": 1}], license="LIC-00001").ok
    prod.download(MANIFEST, tmp_path / "m.pdf", license="LIC-00001", params={"manifestNumber": "1"})
    prod.report("ITEMS_REPORT", licenses=["LIC-00001", "LIC-00003"])
    assert "licenseNumber=LIC-00001" in prod.report_url("ITEMS_REPORT", licenses="LIC-00001")
    prod.smart_lists.list(license="LIC-00001")
    prod.smart_lists.create("Batch", license="LIC-00003")
    # One license list for the whole client.
    assert len(api.requests("GET", "/v2/licenses")) == 1


def test_default_license_is_checked_too(api: Router) -> None:
    with make_client(api, license="LIC-00001") as c:
        assert c.collect("METRC_ACTIVE_ITEMS") == [{"id": 1}]
    with make_client(api, license="LIC-00002") as c, pytest.raises(UnknownLicense):
        c.collect("METRC_ACTIVE_ITEMS")


def test_no_license_means_no_check(prod: T3Client, api: Router) -> None:
    api.add("GET", "/v2/auth/whoami", json={"username": "u"})
    prod.get("/v2/auth/whoami")
    assert api.requests("GET", "/v2/licenses") == []


def test_an_optional_license_filter_is_not_checked(prod: T3Client, api: Router) -> None:
    # /v2/saved-reports takes licenseNumber as an optional filter, not as the license to act as.
    prod.collect("/v2/saved-reports", license="LIC-RETIRED")
    assert api.requests("GET", "/v2/licenses") == []
    assert api.requests("GET", "/v2/saved-reports")[0].url.params["licenseNumber"] == "LIC-RETIRED"


def test_a_license_on_a_route_without_licenseNumber_is_still_checked(prod: T3Client, api: Router) -> None:
    api.add("GET", "/v2/auth/whoami", json={"username": "u"})
    assert prod.get("/v2/auth/whoami", license="LIC-00001") == {"username": "u"}
    with pytest.raises(UnknownLicense):
        prod.get("/v2/auth/whoami", license="LIC-00002")


def test_spec_errors_come_before_the_license_list(prod: T3Client, api: Router) -> None:
    with pytest.raises(t3.SpecError, match="manifestNumber"):
        prod.download(MANIFEST, "m.pdf", license="LIC-00002")
    assert api.calls == []


def test_the_message_caps_a_long_license_list(router: Router) -> None:
    router.add("GET", "/v2/licenses", json=[{"licenseNumber": f"LIC-{n:05}"} for n in range(12, 0, -1)])
    with make_client(router) as c, pytest.raises(UnknownLicense) as info:
        c.collect("METRC_ACTIVE_ITEMS", license="LIC-99999")
    assert str(info.value) == (
        "LIC-99999 isn't one of the licenses this login can use: LIC-00001, LIC-00002, LIC-00003, "
        "LIC-00004, LIC-00005, LIC-00006, LIC-00007, LIC-00008, LIC-00009, LIC-00010 and 2 more."
    )
    assert len(info.value.known) == 12


def test_license_rows_without_a_number_are_ignored(router: Router) -> None:
    router.add("GET", "/v2/licenses", json=[{"licenseName": "no number"}, "junk", {"licenseNumber": "LIC-1"}])
    router.add("GET", "/v2/items", handler=paginated([]))
    with make_client(router) as c:
        c.collect("METRC_ACTIVE_ITEMS", license="LIC-1")
        with pytest.raises(UnknownLicense) as info:
            c.collect("METRC_ACTIVE_ITEMS", license="None")
    assert info.value.known == ["LIC-1"]


# --------------------------------------------------------------------------- when the list can't be loaded


@pytest.mark.parametrize("status", [401, 403, 404])
def test_a_4xx_license_list_turns_the_check_off_for_good(
    router: Router, status: int, caplog: pytest.LogCaptureFixture
) -> None:
    router.add("GET", "/v2/licenses", status=status, json={"detail": "nope"})
    router.add("GET", "/v2/items", handler=paginated([]))
    with make_client(router) as c, caplog.at_level(logging.DEBUG, logger="t3api_utils"):
        c.collect("METRC_ACTIVE_ITEMS", license="ANYTHING")
        c.collect("METRC_ACTIVE_ITEMS", license="ANYTHING")
    assert "Couldn't list this login's licenses, so license numbers aren't checked" in caplog.text
    assert len(router.requests("GET", "/v2/licenses")) == 1
    assert len(router.requests("GET", "/v2/items")) == 2


@pytest.mark.parametrize("body", [[], {"not": "a list"}])
def test_an_empty_license_list_means_no_check(router: Router, body: Any) -> None:
    router.add("GET", "/v2/licenses", json=body)
    router.add("GET", "/v2/items", handler=paginated([]))
    with make_client(router) as c:
        c.collect("METRC_ACTIVE_ITEMS", license="ANYTHING")
        c.collect("METRC_ACTIVE_ITEMS", license="ANYTHING")
    assert len(router.requests("GET", "/v2/licenses")) == 1


def test_a_5xx_license_list_skips_the_check_without_caching(router: Router) -> None:
    router.add("GET", "/v2/licenses", status=500, json={"detail": "boom"})
    router.add("GET", "/v2/items", handler=paginated([]))
    with make_client(router) as c:
        c.collect("METRC_ACTIVE_ITEMS", license="ANYTHING")
        router.add("GET", "/v2/licenses", json=LICENSES)  # it recovers
        with pytest.raises(UnknownLicense):
            c.collect("METRC_ACTIVE_ITEMS", license="ANYTHING")
    assert len(router.requests("GET", "/v2/items")) == 1


def test_a_network_failure_listing_licenses_skips_the_check_without_caching(router: Router) -> None:
    def offline(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("offline", request=request)

    router.add("GET", "/v2/licenses", handler=offline)
    router.add("GET", "/v2/items", handler=paginated([]))
    with make_client(router) as c:
        c.collect("METRC_ACTIVE_ITEMS", license="ANYTHING")
        router.add("GET", "/v2/licenses", json=LICENSES)
        with pytest.raises(UnknownLicense):
            c.collect("METRC_ACTIVE_ITEMS", license="ANYTHING")


def test_network_error_type_is_exported() -> None:
    assert t3.NetworkError is NetworkError
    assert t3.UnknownLicense is UnknownLicense


# --------------------------------------------------------------------------- sandbox


@pytest.fixture
def sandbox_api(router: Router) -> Router:
    router.add("POST", "/v2/auth/sandbox", json={"accessToken": "sandbox-jwt"})
    router.add("GET", "/v2/auth/whoami", json={"hostname": "sandbox-me.metrc.com"})
    router.add("GET", "/v2/licenses", json=SANDBOX_LICENSES)
    router.add("GET", "/v2/items", handler=paginated([]))
    router.add("POST", DISCONTINUE, json={"message": "Dry run"})
    return router


def test_sandbox_raises_for_a_production_license(sandbox_api: Router) -> None:
    with make_client(sandbox_api) as c:
        c.enter_sandbox()
        c.collect("METRC_ACTIVE_ITEMS", license="SF-SBX-1-101")
        with pytest.raises(UnknownLicense) as info:
            c.collect("METRC_ACTIVE_ITEMS", license=["SF-SBX-1-101", "LIC-PROD"])
    assert str(info.value) == (
        "LIC-PROD isn't one of the licenses this login can use: SF-SBX-1-101, SF-SBX-2-101. "
        "The sandbox has its own licenses, separate from production ones."
    )
    assert len(sandbox_api.requests("GET", "/v2/items")) == 1


def test_sandbox_checks_licenses_on_writes(sandbox_api: Router) -> None:
    with make_client(sandbox_api) as c:
        c.enter_sandbox()
        c.post(DISCONTINUE, license="SF-SBX-1-101", json=[{"id": 1}])
        with pytest.raises(UnknownLicense):
            c.post(DISCONTINUE, license="LIC-PROD", json=[{"id": 1}])
    assert len(sandbox_api.requests("POST", DISCONTINUE)) == 1


def test_sandbox_report_checks_its_licenses(sandbox_api: Router) -> None:
    sandbox_api.add("GET", "/v2/items/report", content=b"a\n", headers={"content-type": "text/csv"})
    with make_client(sandbox_api) as c:
        c.enter_sandbox()
        c.license = "SF-SBX-1-101"
        c.report("ITEMS_REPORT")
        with pytest.raises(UnknownLicense, match="LIC-PROD"):
            c.report("ITEMS_REPORT", licenses=["SF-SBX-1-101", "LIC-PROD"])
    assert len(sandbox_api.requests("GET", "/v2/items/report")) == 1


def test_enter_sandbox_lists_licenses_again(router: Router) -> None:
    router.add("GET", "/v2/licenses", json=LICENSES)
    router.add("GET", "/v2/items", handler=paginated([]))
    router.add("POST", "/v2/auth/sandbox", json={"accessToken": "sandbox-jwt"})
    router.add("GET", "/v2/auth/whoami", json={"hostname": "sandbox-me.metrc.com"})
    with make_client(router) as c:
        c.collect("METRC_ACTIVE_ITEMS", license="LIC-00001")
        c.collect("METRC_ACTIVE_ITEMS", license="LIC-00003")
        assert len(router.requests("GET", "/v2/licenses")) == 1
        router.add("GET", "/v2/licenses", json=SANDBOX_LICENSES)
        c.enter_sandbox()
        with pytest.raises(UnknownLicense, match="separate from production"):
            c.collect("METRC_ACTIVE_ITEMS", license="LIC-00001")
        c.collect("METRC_ACTIVE_ITEMS", license="SF-SBX-2-101")
    assert len(router.requests("GET", "/v2/licenses")) == 2


def test_sandbox_license_check_skipped_when_licenses_fail(sandbox_api: Router) -> None:
    sandbox_api.add("GET", "/v2/licenses", status=403, json={"detail": "nope"})
    with make_client(sandbox_api) as c:
        c.enter_sandbox()
        c.collect("METRC_ACTIVE_ITEMS", license="LIC-PROD")
        c.collect("METRC_ACTIVE_ITEMS", license="LIC-PROD")
    assert len(sandbox_api.requests("GET", "/v2/licenses")) == 1
    assert len(sandbox_api.requests("GET", "/v2/items")) == 2
