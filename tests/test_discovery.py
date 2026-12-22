"""derive_tools (issue #16): read-only default, writes gated."""

from __future__ import annotations

import pytest
from django import forms
from django.contrib.contenttypes.models import ContentType
from django.http import HttpResponse
from django.urls import path
from django.views.generic import CreateView, DetailView, FormView, ListView, UpdateView

from insight_ui_webmcp.discovery import derive_tools, form_input_schema


class ContactForm(forms.Form):
    name = forms.CharField(label="Name")
    age = forms.IntegerField(required=False)
    subscribe = forms.BooleanField(required=False)


class ProductList(ListView):
    model = None
    queryset = []


class ProductDetail(DetailView):
    model = None
    queryset = []


class ContactView(FormView):
    form_class = ContactForm
    template_name = "contact.html"


class ContentTypeCreateView(CreateView):
    model = ContentType
    fields = ["app_label", "model"]
    template_name = "ct_form.html"


class ContentTypeUpdateView(UpdateView):
    model = ContentType
    fields = ["app_label", "model"]
    template_name = "ct_form.html"


def unverified_fbv(request):
    return HttpResponse("mutates state")


def safe_ping(request):
    return HttpResponse("pong")


safe_ping.webmcp_read_only = True


urlpatterns = [
    path("products/", ProductList.as_view(), name="product-list"),
    path("products/<int:pk>/", ProductDetail.as_view(), name="product-detail"),
    path("items/<uuid:item_id>/<slug:slug>/", ProductDetail.as_view(), name="item-detail"),
    path("contact/", ContactView.as_view(), name="contact"),
    path("types/new/", ContentTypeCreateView.as_view(), name="type-create"),
    path("types/<int:pk>/edit/", ContentTypeUpdateView.as_view(), name="type-edit"),
    path("mutate/", unverified_fbv, name="mutate-state"),
    path("ping/", safe_ping, name="safe-ping"),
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
    detail_schema = tools["product_detail"]["inputSchema"]
    assert detail_schema["required"] == ["pk"]
    assert detail_schema["properties"]["pk"] == {"type": "integer"}
    contact = tools["contact"]
    assert contact["consequential"] is True
    assert contact["enabled"] is False
    assert contact["method"] == "POST"
    assert "name" in contact["inputSchema"]["properties"]


@pytest.mark.integration
def test_enable_writes_is_explicit_opt_in() -> None:
    tools = {t["id"]: t for t in derive_tools(_Urlconf, enable_writes=True)}
    assert tools["contact"]["enabled"] is True


@pytest.mark.integration
def test_plain_function_views_not_auto_enabled_unless_marked_read_only() -> None:
    tools = {t["id"]: t for t in derive_tools(_Urlconf)}
    assert "mutate_state" not in tools
    assert "safe_ping" in tools
    assert tools["safe_ping"]["enabled"] is True
    assert tools["safe_ping"]["method"] == "GET"
    assert tools["safe_ping"]["annotations"]["readOnlyHint"] is True


@pytest.mark.integration
def test_modelform_views_without_explicit_form_class_derive_fields() -> None:
    tools = {t["id"]: t for t in derive_tools(_Urlconf)}
    create_tool = tools["type_create"]
    assert create_tool["consequential"] is True
    assert create_tool["enabled"] is False
    assert create_tool["method"] == "POST"
    assert set(create_tool["inputSchema"]["properties"]) == {"app_label", "model"}
    assert set(create_tool["inputSchema"]["required"]) == {"app_label", "model"}

    update_tool = tools["type_edit"]
    assert update_tool["inputSchema"]["properties"]["pk"] == {"type": "integer"}
    assert "app_label" in update_tool["inputSchema"]["properties"]
    assert "pk" in update_tool["inputSchema"]["required"]


@pytest.mark.integration
def test_path_converter_types() -> None:
    tools = {t["id"]: t for t in derive_tools(_Urlconf)}
    props = tools["item_detail"]["inputSchema"]["properties"]
    assert props["item_id"] == {"type": "string", "format": "uuid"}
    assert props["slug"] == {"type": "string"}


@pytest.mark.integration
def test_colliding_tool_ids_are_disambiguated_deterministically() -> None:
    class _CollisionUrlconf:
        urlpatterns = [
            path("a/", ProductList.as_view(), name="item-list"),
            path("b/", ProductList.as_view(), name="item_list"),
            path("c/", ProductList.as_view(), name="item--list"),
        ]

    tools = derive_tools(_CollisionUrlconf)
    assert [t["id"] for t in tools] == ["item_list", "item_list_2", "item_list_3"]
    assert [t["url_name"] for t in tools] == ["item-list", "item_list", "item--list"]
