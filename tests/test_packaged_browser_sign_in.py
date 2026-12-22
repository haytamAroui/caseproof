"""The synthetic browser probe must use the actual UI session, never replay the login."""
from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any, cast
from unittest.mock import Mock

import pytest
from playwright.sync_api import Page

from scripts.packaged_dossier_probe import _sign_in_browser

ORIGIN = "https://synthetic.invalid"


@pytest.mark.parametrize(
    ("login_status", "catalog_status", "header", "error"),
    [
        (200, 200, "Bearer ephemeral-token", None),
        (401, 200, "Bearer ephemeral-token", "Packaged login failed"),
        (200, 403, "Bearer ephemeral-token", "Packaged authenticated catalog failed"),
        (200, 200, None, "valid bearer"),
        (200, 200, "Basic secret-not-to-print", "valid bearer"),
        (200, 200, "Bearer two words", "valid bearer"),
    ],
)
def test_browser_session_survives_unavailable_login_response_body(
    login_status: int, catalog_status: int, header: str | None, error: str | None,
) -> None:
    login = Mock(url=ORIGIN + "/v2/workspace/session", status=login_status)
    login.request.method = "POST"
    login.json.side_effect = AssertionError("Previous document's body is unavailable")
    catalog = Mock(url=ORIGIN + "/v2/workspace/matters", status=catalog_status)
    catalog.request.method = "GET"
    catalog.request.header_value.return_value = header
    page = Mock()

    @contextmanager
    def expect_response(predicate: Callable[[Any], bool]) -> Iterator[SimpleNamespace]:
        # Both listeners must be armed before the single click; even an immediate
        # catalog GET during the document transition must not be missed.
        page.get_by_role.return_value.click.assert_not_called()
        target, = (r for r in (catalog, login) if predicate(r))
        for wrong_method, wrong_url in (
            (target.request.method, target.url.replace("synthetic.invalid", "other.invalid")),
            ("OPTIONS", target.url),
        ):
            assert not predicate(SimpleNamespace(url=wrong_url, request=SimpleNamespace(method=wrong_method)))
        yield SimpleNamespace(value=target)

    page.expect_response.side_effect = expect_response
    if error is not None:
        with pytest.raises(RuntimeError, match=error) as exc:
            _sign_in_browser(cast(Page, page), ORIGIN, "synthetic@example.invalid", "fixture-password")
        assert "secret-not-to-print" not in str(exc.value)
        assert "ephemeral-token" not in str(exc.value)
    else:
        assert _sign_in_browser(cast(Page, page), ORIGIN, "synthetic@example.invalid", "fixture-password") == "ephemeral-token"
        catalog.request.header_value.assert_called_once_with("authorization")
        page.get_by_text.return_value.first.wait_for.assert_called_once()
    login.json.assert_not_called()
    if login_status != 200 or catalog_status != 200:
        catalog.request.header_value.assert_not_called()
    page.get_by_role.return_value.click.assert_called_once()
