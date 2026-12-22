"""WebMcpMiddleware (issue #15): opt-in, HTML-only, admin-skip, nonce."""

from __future__ import annotations

import gzip

import pytest
from django.http import HttpResponse, JsonResponse
from django.test import RequestFactory, override_settings

from insight_ui_webmcp.middleware import WebMcpMiddleware

HTML = "<html><head><title>t</title></head><body>hi</body></html>"
MW = "insight_ui_webmcp.middleware.WebMcpMiddleware"


def _run(path="/", response=None, **request_kwargs):
    rf = RequestFactory()
    request = rf.get(path)
    for key, value in request_kwargs.items():
        setattr(request, key, value)
    middleware = WebMcpMiddleware(lambda req: response or HttpResponse(HTML))
    return middleware(request)


@pytest.mark.integration
@override_settings(WEBMCP_ENABLED=True)
def test_injects_script_into_html() -> None:
    body = _run().content.decode()
    assert 'data-insight-ui-webmcp="register"></script>' in body
    assert body.index("register") < body.index("</head>")


@pytest.mark.integration
def test_disabled_by_default() -> None:
    assert "webmcp" not in _run().content.decode()


@pytest.mark.integration
@override_settings(WEBMCP_ENABLED=True)
def test_skips_admin_and_json_and_already_wired() -> None:
    assert "webmcp" not in _run(path="/admin/login/").content.decode()
    assert "webmcp" not in _run(response=JsonResponse({"a": 1})).content.decode()
    wired = HttpResponse(
        HTML.replace("</head>", '<script data-insight-ui-webmcp="register"></script></head>')
    )
    assert _run(response=wired).content.decode().count("register") == 1


@pytest.mark.integration
@override_settings(WEBMCP_ENABLED=True)
def test_copies_csp_nonce_without_extra_whitespace() -> None:
    body = _run(csp_nonce="abc123").content.decode()
    assert 'data-insight-ui-webmcp="register" nonce="abc123"></script>' in body


@pytest.mark.integration
@override_settings(WEBMCP_ENABLED=True)
def test_skips_encoded_responses() -> None:
    compressed = gzip.compress(HTML.encode("utf-8"))
    encoded = HttpResponse(compressed, content_type="text/html; charset=utf-8")
    encoded["Content-Encoding"] = "gzip"
    result = _run(response=encoded)
    assert result.content == compressed
    assert result["Content-Encoding"] == "gzip"
