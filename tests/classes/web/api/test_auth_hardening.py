"""Focused unit tests for authentication hardening.

Covers same-origin CSRF checks, cookie flags, baseline security headers,
no-store auth responses, and the bounded passkey rate limiter. No server is
started; handlers are built directly with mocked requests and responses.
"""

from unittest.mock import MagicMock as Mock

import pytest

from app.classes.controllers.passkey_controller import PasskeyController
from app.classes.helpers.helpers import MASTER_CONFIG
from app.classes.web.base_api_handler import BaseApiHandler
from app.classes.web.base_handler import BaseHandler, _origin_matches_host
from app.classes.web.routes.api.auth.login import ApiAuthLoginHandler
from app.classes.web.routes.api.auth.passkey import (
    FixedWindowRateLimiter,
    enforce_passkey_rate_limit,
)

CSRF_ERROR = {
    "status": "error",
    "error": "CSRF_REJECTED",
    "error_data": "Cross-site request rejected",
}
RATE_LIMIT_ERROR = {
    "status": "error",
    "error": "TOO_MANY_ATTEMPTS",
    "error_data": "Too many passkey attempts. Try again shortly.",
}


def build_handler(
    handler_cls=BaseApiHandler,
    method="POST",
    headers=None,
    remote_ip="127.0.0.1",
    trusted_proxies=None,
    host="example.com",
    path="/api/v2/test/",
):
    """Build a handler with mocked request/response plumbing."""
    handler = handler_cls.__new__(handler_cls)
    handler.request = Mock()
    handler.request.method = method
    handler.request.headers = dict(headers or {})
    handler.request.remote_ip = remote_ip
    handler.request.host = host
    handler.request.path = path
    handler.helper = Mock()
    handler.helper.get_setting.side_effect = lambda key, default=False: (
        trusted_proxies if key == "trusted_proxies" else default
    )
    handler.finish_json = Mock()
    handler.set_header = Mock()
    handler.set_cookie = Mock()
    handler.get_remote_ip = Mock(return_value=remote_ip)
    return handler


@pytest.mark.parametrize(
    ("origin", "host", "forwarded_host", "expected"),
    [
        ("https://example.com:8443", "example.com:8443", None, True),
        ("https://EXAMPLE.com:8443", " example.com:8443 ", None, True),
        ("http://localhost:8443", "localhost:8443", None, True),
        ("https://example.com/path", "example.com", None, True),
        ("https://evil.example", "example.com:8443", None, False),
        ("https://example.com.evil.test", "example.com", None, False),
        ("null", "example.com", None, False),
        ("NULL", "example.com", None, False),
        ("", "example.com", None, False),
        ("not-a-url", "example.com", None, False),
        ("javascript:alert(1)", "example.com", None, False),
        ("https://example.com", "", None, False),
        ("https://example.com:8443", "internal:8443", "example.com:8443", True),
        (
            "https://example.com:8443",
            "internal:8443",
            "example.com:8443, proxy.internal",
            True,
        ),
        ("https://evil.example", "internal:8443", "example.com:8443", False),
    ],
)
def test_origin_matches_host(origin, host, forwarded_host, expected) -> None:
    assert _origin_matches_host(origin, host, forwarded_host) is expected


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_same_origin_mutation_is_allowed(method) -> None:
    handler = build_handler(
        method=method,
        headers={"Host": "example.com:8443", "Origin": "https://example.com:8443"},
    )

    assert handler._reject_cross_site_mutation() is False
    handler.finish_json.assert_not_called()


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_cross_origin_mutation_is_rejected(method) -> None:
    handler = build_handler(
        method=method,
        headers={"Host": "example.com:8443", "Origin": "https://evil.example"},
    )

    assert handler._reject_cross_site_mutation() is True
    handler.finish_json.assert_called_once_with(403, CSRF_ERROR)


def test_null_origin_is_rejected() -> None:
    handler = build_handler(
        method="POST",
        headers={"Host": "example.com", "Origin": "null"},
    )

    assert handler._reject_cross_site_mutation() is True
    handler.finish_json.assert_called_once_with(403, CSRF_ERROR)


def test_matching_referer_is_allowed_and_mismatch_rejected() -> None:
    allowed = build_handler(
        method="POST",
        headers={
            "Host": "example.com",
            "Referer": "https://example.com/mallard/login",
        },
    )
    rejected = build_handler(
        method="POST",
        headers={
            "Host": "example.com",
            "Referer": "https://evil.example/page",
        },
    )

    assert allowed._reject_cross_site_mutation() is False
    allowed.finish_json.assert_not_called()
    assert rejected._reject_cross_site_mutation() is True
    rejected.finish_json.assert_called_once_with(403, CSRF_ERROR)


def test_request_without_origin_or_referer_is_allowed() -> None:
    handler = build_handler(
        method="POST",
        headers={"Host": "example.com", "Authorization": "Bearer key"},
    )

    assert handler._reject_cross_site_mutation() is False
    handler.finish_json.assert_not_called()


def test_safe_methods_ignore_cross_site_origin() -> None:
    handler = build_handler(
        method="GET",
        headers={"Host": "example.com", "Origin": "https://evil.example"},
    )

    assert handler._reject_cross_site_mutation() is False
    handler.finish_json.assert_not_called()


def test_forwarded_host_only_trusted_for_configured_proxy() -> None:
    trusted = build_handler(
        method="POST",
        headers={
            "Host": "internal:8443",
            "Origin": "https://public.example:8443",
            "X-Forwarded-Host": "public.example:8443",
        },
        remote_ip="10.0.0.2",
        trusted_proxies=["10.0.0.2"],
    )
    untrusted = build_handler(
        method="POST",
        headers={
            "Host": "internal:8443",
            "Origin": "https://public.example:8443",
            "X-Forwarded-Host": "public.example:8443",
        },
        remote_ip="203.0.113.9",
        trusted_proxies=["10.0.0.2"],
    )

    assert trusted._reject_cross_site_mutation() is False
    trusted.finish_json.assert_not_called()
    assert untrusted._reject_cross_site_mutation() is True
    untrusted.finish_json.assert_called_once_with(403, CSRF_ERROR)


def test_api_handler_xsrf_check_wires_origin_validation() -> None:
    same_origin = build_handler(
        headers={"Host": "example.com", "Origin": "https://example.com"}
    )
    cross_origin = build_handler(
        headers={"Host": "example.com", "Origin": "https://evil.example"}
    )
    api_key_no_origin = build_handler(
        headers={"Host": "example.com", "Authorization": "Bearer key"}
    )

    same_origin.check_xsrf_cookie()
    api_key_no_origin.check_xsrf_cookie()
    cross_origin.check_xsrf_cookie()

    same_origin.finish_json.assert_not_called()
    api_key_no_origin.finish_json.assert_not_called()
    cross_origin.finish_json.assert_called_once_with(403, CSRF_ERROR)


def test_default_headers_remove_wildcard_cors_and_add_security_headers() -> None:
    handler = BaseApiHandler.__new__(BaseApiHandler)
    headers = {}
    handler.set_header = lambda name, value: headers.__setitem__(name, value)

    handler.set_default_headers()

    assert not any(name.lower().startswith("access-control-") for name in headers)
    assert headers["X-Content-Type-Options"] == "nosniff"
    assert headers["X-Frame-Options"] == "DENY"
    assert headers["Referrer-Policy"] == "no-referrer"
    assert headers["Permissions-Policy"] == "camera=(), microphone=(), geolocation=()"


def test_options_returns_204_without_body_or_cors() -> None:
    handler = BaseApiHandler.__new__(BaseApiHandler)
    handler.set_status = Mock()
    handler.set_header = Mock()
    handler.finish = Mock()

    handler.options()

    handler.set_status.assert_called_once_with(204)
    handler.set_header.assert_not_called()
    handler.finish.assert_called_once_with()


def test_set_no_store_headers() -> None:
    handler = BaseApiHandler.__new__(BaseApiHandler)
    headers = {}
    handler.set_header = lambda name, value: headers.__setitem__(name, value)

    handler.set_no_store_headers()

    assert headers == {"Cache-Control": "no-store", "Pragma": "no-cache"}


def test_set_token_cookie_is_httponly_secure_lax() -> None:
    handler = BaseHandler.__new__(BaseHandler)
    handler.set_cookie = Mock()

    handler.set_token_cookie("session-token", 5)

    handler.set_cookie.assert_called_once_with(
        "token",
        "session-token",
        expires_days=5,
        httponly=True,
        secure=True,
        samesite="Lax",
    )


def test_login_set_current_user_uses_hardened_cookie() -> None:
    handler = ApiAuthLoginHandler.__new__(ApiAuthLoginHandler)
    handler.helper = Mock()
    handler.helper.get_setting.return_value = 7
    handler.set_cookie = Mock()

    handler.set_current_user(1, "session-token")

    handler.set_cookie.assert_called_once_with(
        "token",
        "session-token",
        expires_days=7,
        httponly=True,
        secure=True,
        samesite="Lax",
    )


def test_fixed_window_rate_limiter_enforces_limit_and_retry_after() -> None:
    now = [100.0]
    limiter = FixedWindowRateLimiter(limit=3, window_seconds=60, clock=lambda: now[0])

    assert limiter.check("203.0.113.5") == (True, 0)
    assert limiter.check("203.0.113.5") == (True, 0)
    assert limiter.check("203.0.113.5") == (True, 0)
    assert limiter.check("203.0.113.5") == (False, 60)
    assert limiter.check("203.0.113.5") == (False, 60)
    # Another IP has its own independent window.
    assert limiter.check("203.0.113.6") == (True, 0)

    now[0] = 159.5
    assert limiter.check("203.0.113.5") == (False, 1)
    now[0] = 160.0
    assert limiter.check("203.0.113.5") == (True, 0)


def test_fixed_window_rate_limiter_bounds_memory_and_prunes() -> None:
    now = [0.0]
    limiter = FixedWindowRateLimiter(
        limit=2,
        window_seconds=60,
        max_keys=4,
        clock=lambda: now[0],
    )

    for index in range(4):
        assert limiter.check(f"ip-{index}") == (True, 0)
    assert len(limiter) == 4

    # A fifth key evicts the oldest entry instead of growing without bound.
    assert limiter.check("ip-4") == (True, 0)
    assert len(limiter) == 4

    # Expired windows are pruned on the next check.
    now[0] = 61.0
    assert limiter.check("ip-5") == (True, 0)
    assert len(limiter) == 1


def test_passkey_rate_limit_returns_429_json_and_retry_after() -> None:
    now = [0.0]
    limiter = FixedWindowRateLimiter(limit=2, window_seconds=60, clock=lambda: now[0])
    handler = build_handler(remote_ip="203.0.113.5")

    assert enforce_passkey_rate_limit(handler, limiter) is True
    assert enforce_passkey_rate_limit(handler, limiter) is True
    handler.finish_json.assert_not_called()

    assert enforce_passkey_rate_limit(handler, limiter) is False
    handler.set_header.assert_called_once_with("Retry-After", "60")
    handler.finish_json.assert_called_once_with(429, RATE_LIMIT_ERROR)


def test_passkey_rp_name_defaults_to_mallard() -> None:
    assert MASTER_CONFIG["passkey_rp_name"] == "Mallard"
    helper = Mock()
    helper.get_setting.side_effect = lambda key, default=None: default
    controller = PasskeyController(Mock(), helper)

    assert controller.get_rp_name() == "Mallard"
