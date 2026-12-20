"""derive_tools (issue #16): read-only default, writes gated."""

from __future__ import annotations

import pytest
from django import forms
from django.http import HttpResponse
from django.urls import path
from django.views.generic import FormView, ListView

from insight_ui_webmcp.discovery import derive_tools, form_input_schema


class ContactForm(forms.Form):
    name = forms.CharField(label="Name")
    age = forms.IntegerField(required=False)
    subscribe = forms.BooleanField(required=False)


class ProductList(ListView):
    model = None
    queryset = []


class ContactView(FormView):
    form_class = ContactForm
    template_name = "contact.html"


def ping(request):
    return HttpResponse("pong")


urlpatterns = [
    path("products/", ProductList.as_view(), name="product-list"),
    path("products/<int:pk>/", ping, name="product-detail"),
    path("contact/", ContactView.as_view(), name="contact"),
]


class _Urlconf:
    pass


_Urlconf.urlpatterns = urlpatterns


@pytest.mark.unit
def test_form_schema_types_and_required() -> None:
    schema = form_input_schema(ContactForm)
    assert schema["properties"]["age"]["type"] == "integer"
    assert schema["properties"]["subscribe"]["type"] == "boolean"
    assert schema["required"] == ["name"]


@pytest.mark.integration
def test_read_tools_enabled_write_tools_disabled_by_default() -> None:
    tools = {t["id"]: t for t in derive_tools(_Urlconf)}
    assert tools["product_list"]["enabled"] is True
    assert tools["product_list"]["annotations"]["readOnlyHint"] is True
    assert tools["product_detail"]["inputSchema"]["required"] == ["pk"]
    contact = tools["contact"]
    assert contact["consequential"] is True
    assert contact["enabled"] is False
    assert contact["method"] == "POST"
    assert "name" in contact["inputSchema"]["properties"]


@pytest.mark.integration
def test_enable_writes_is_explicit_opt_in() -> None:
    tools = {t["id"]: t for t in derive_tools(_Urlconf, enable_writes=True)}
    assert tools["contact"]["enabled"] is True
