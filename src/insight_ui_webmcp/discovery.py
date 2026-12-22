"""Derive starter tool handlers from Django views and forms (issue #16).

Read-only by default: list/detail/template views (and function views
explicitly marked with ``webmcp_read_only = True``) become enabled
read-only tools. Plain function views without an explicit read-only
marker are skipped so potentially state-mutating views are never
auto-enabled as read-only GET tools. Form views (anything with
``form_class``, ``model`` + ``fields``, or a create/update/delete base)
become consequential tools that stay ``enabled: False`` unless the host
explicitly passes ``enable_writes``. Nothing here executes a view; it
only describes candidate tools for the host to review, mirroring the
manifest shape used by ``webmcp_prepare``.
"""

from __future__ import annotations

import re
from typing import Any

from django import forms
from django.urls import URLPattern, URLResolver, get_resolver
from django.urls.converters import IntConverter, UUIDConverter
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


def _resolve_form_class(view_class: type) -> type[forms.BaseForm] | None:
    form_class = getattr(view_class, "form_class", None)
    if form_class is not None:
        return form_class
    fields = getattr(view_class, "fields", None)
    if fields is None:
        return None
    model = getattr(view_class, "model", None)
    if model is None:
        queryset = getattr(view_class, "queryset", None)
        model = getattr(queryset, "model", None)
    if model is None:
        return None
    return forms.modelform_factory(model, fields=fields)


def _classify(callback: Any) -> tuple[bool, type[forms.BaseForm] | None] | None:
    """Return (is_write, form_class) or None when the view is not derivable."""
    view_class = _view_class(callback)
    if view_class is None:
        if getattr(callback, "webmcp_read_only", False) is True:
            return False, None
        return None
    form_class = _resolve_form_class(view_class)
    if issubclass(view_class, WRITE_BASES) or form_class is not None:
        return True, form_class
    if issubclass(view_class, READ_BASES):
        return False, None
    return None


def _converter_property(converter: Any) -> dict[str, Any]:
    if isinstance(converter, IntConverter):
        return {"type": "integer"}
    if isinstance(converter, UUIDConverter):
        return {"type": "string", "format": "uuid"}
    return {"type": "string"}


def _walk(patterns, namespace: str = ""):
    for pattern in patterns:
        if isinstance(pattern, URLResolver):
            ns = f"{namespace}{pattern.namespace}:" if pattern.namespace else namespace
            yield from _walk(pattern.url_patterns, ns)
        elif isinstance(pattern, URLPattern) and pattern.name:
            yield namespace + pattern.name, pattern


def _tool_id(url_name: str) -> str:
    return re.sub(r"[^a-z0-9_]+", "_", url_name.lower()).strip("_")


def _unique_tool_id(base_id: str, seen: set[str]) -> str:
    candidate = base_id or "tool"
    if candidate not in seen:
        seen.add(candidate)
        return candidate
    suffix = 2
    while f"{candidate}_{suffix}" in seen:
        suffix += 1
    unique = f"{candidate}_{suffix}"
    seen.add(unique)
    return unique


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
        tool_id = _unique_tool_id(_tool_id(url_name), seen)
        converters = getattr(pattern.pattern, "converters", {}) or {}
        if form_class is not None:
            schema = form_input_schema(form_class)
            if converters:
                required = list(schema.get("required", []))
                for name, converter in converters.items():
                    if name not in schema["properties"]:
                        schema["properties"][name] = _converter_property(converter)
                        if name not in required:
                            required.append(name)
                if required:
                    schema["required"] = required
        else:
            schema = {
                "type": "object",
                "properties": {
                    name: _converter_property(converter) for name, converter in converters.items()
                },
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
