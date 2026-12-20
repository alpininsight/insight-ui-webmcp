"""Derive starter tool handlers from Django views and forms (issue #16).

Read-only by default: list/detail/template/function views become enabled
read-only tools. Form views (anything with ``form_class`` or a
create/update/delete base) become consequential tools that stay
``enabled: False`` unless the host explicitly passes ``enable_writes``.
Nothing here executes a view; it only describes candidate tools for the
host to review, mirroring the manifest shape used by ``webmcp_prepare``.
"""

from __future__ import annotations

import re
from typing import Any

from django import forms
from django.urls import URLPattern, URLResolver, get_resolver
from django.views.generic import (
    CreateView,
    DeleteView,
    DetailView,
    FormView,
    ListView,
    TemplateView,
    UpdateView,
)

WRITE_BASES = (CreateView, UpdateView, DeleteView, FormView)
READ_BASES = (ListView, DetailView, TemplateView)

_FIELD_TYPES: list[tuple[type, str]] = [
    (forms.BooleanField, "boolean"),
    (forms.IntegerField, "integer"),
    (forms.FloatField, "number"),
    (forms.DecimalField, "number"),
]


def form_input_schema(form_class: type[forms.BaseForm]) -> dict[str, Any]:
    """JSON-Schema object describing a form's fields."""
    properties: dict[str, Any] = {}
    required: list[str] = []
    for name, field in form_class.base_fields.items():
        json_type = "string"
        for field_type, candidate in _FIELD_TYPES:
            if isinstance(field, field_type):
                json_type = candidate
                break
        prop: dict[str, Any] = {"type": json_type}
        if field.label:
            prop["title"] = str(field.label)
        if field.help_text:
            prop["description"] = str(field.help_text)
        properties[name] = prop
        if field.required:
            required.append(name)
    schema: dict[str, Any] = {"type": "object", "properties": properties}
    if required:
        schema["required"] = required
    return schema


def _view_class(callback: Any) -> type | None:
    return getattr(callback, "view_class", None)


def _classify(callback: Any) -> tuple[bool, type[forms.BaseForm] | None] | None:
    """Return (is_write, form_class) or None when the view is not derivable."""
    view_class = _view_class(callback)
    if view_class is None:
        return False, None  # plain function view: treat as read-only GET
    form_class = getattr(view_class, "form_class", None)
    if issubclass(view_class, WRITE_BASES) or form_class is not None:
        return True, form_class
    if issubclass(view_class, READ_BASES):
        return False, None
    return None


def _walk(patterns, namespace: str = ""):
    for pattern in patterns:
        if isinstance(pattern, URLResolver):
            ns = f"{namespace}{pattern.namespace}:" if pattern.namespace else namespace
            yield from _walk(pattern.url_patterns, ns)
        elif isinstance(pattern, URLPattern) and pattern.name:
            yield namespace + pattern.name, pattern


def _tool_id(url_name: str) -> str:
    return re.sub(r"[^a-z0-9_]+", "_", url_name.lower()).strip("_")


def derive_tools(urlconf: Any = None, *, enable_writes: bool = False) -> list[dict[str, Any]]:
    """Describe candidate tools for every named route in *urlconf*.

    Write tools are ``consequential`` and disabled unless *enable_writes*
    is explicitly true; read tools carry ``readOnlyHint``.
    """
    resolver = get_resolver(urlconf)
    tools: list[dict[str, Any]] = []
    seen: set[str] = set()
    for url_name, pattern in _walk(resolver.url_patterns):
        classified = _classify(pattern.callback)
        if classified is None:
            continue
        is_write, form_class = classified
        tool_id = _tool_id(url_name)
        if tool_id in seen:
            continue
        seen.add(tool_id)
        converters = getattr(pattern.pattern, "converters", {}) or {}
        if form_class is not None:
            schema = form_input_schema(form_class)
        else:
            schema = {
                "type": "object",
                "properties": {name: {"type": "string"} for name in converters},
            }
            if converters:
                schema["required"] = list(converters)
        tools.append(
            {
                "id": tool_id,
                "name": url_name.replace(":", " ").replace("-", " ").replace("_", " ").title(),
                "description": (
                    f"{'Submit' if is_write else 'Read'} via Django view '{url_name}'."
                ),
                "url_name": url_name,
                "method": "POST" if is_write else "GET",
                "consequential": is_write,
                "enabled": enable_writes if is_write else True,
                "inputSchema": schema,
                "annotations": {"readOnlyHint": not is_write},
            }
        )
    return tools
