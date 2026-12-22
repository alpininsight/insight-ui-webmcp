"""Optional middleware that injects the WebMCP runtime (issue #15).

Opt-in twice over: the host must add this middleware *and* set
``WEBMCP_ENABLED = True``. Only ``text/html`` responses are touched, the
admin is skipped, and a CSP nonce on the request (``request.csp_nonce``,
as set by django-csp) is copied onto the injected script tag. Pages that
already load the runtime via ``{% webmcp_assets %}`` are left alone.
"""

from __future__ import annotations

from django.conf import settings
from django.utils.html import format_html
from django.utils.safestring import mark_safe

from insight_ui_webmcp.assets import register_url

MARKER = 'data-insight-ui-webmcp="register"'


class WebMcpMiddleware:
    """Inject the register script before ``</head>`` in HTML responses."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if getattr(settings, "WEBMCP_ENABLED", False) is not True:
            return response
        if request.path.startswith(self._admin_prefix()):
            return response
        content_type = response.get("Content-Type", "")
        if not content_type.startswith("text/html"):
            return response
        if getattr(response, "streaming", False):
            return response
        if response.has_header("Content-Encoding"):
            return response
        body = response.content.decode(response.charset or "utf-8", errors="replace")
        if MARKER in body or "</head>" not in body:
            return response

        nonce = getattr(request, "csp_nonce", None)
        nonce_attr = format_html(' nonce="{}"', nonce) if nonce else ""
        script = format_html(
            '<script src="{}" defer {}{}></script>',
            register_url(),
            mark_safe(MARKER),
            nonce_attr,
        )
        token = getattr(settings, "WEBMCP_ORIGIN_TRIAL_TOKEN", "")
        meta = ""
        if isinstance(token, str) and token.strip():
            meta = format_html('<meta http-equiv="origin-trial" content="{}">', token.strip())
        body = body.replace("</head>", f"    {meta}{script}\n</head>", 1)
        response.content = body.encode(response.charset or "utf-8")
        if response.has_header("Content-Length"):
            response["Content-Length"] = str(len(response.content))
        return response

    @staticmethod
    def _admin_prefix() -> str:
        return getattr(settings, "WEBMCP_MIDDLEWARE_ADMIN_PREFIX", "/admin/")
