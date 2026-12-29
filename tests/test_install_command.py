"""webmcp_install wiring (issue #14): dry-run, apply, idempotence."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from django.core.management import call_command
from django.test import override_settings

from insight_ui_webmcp.installer import wire_settings, wire_template
from insight_ui_webmcp.management.commands.webmcp_install import _template_path

SETTINGS = """SECRET_KEY = "x"
INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.staticfiles",
]
STATIC_URL = "/static/"
"""

TEMPLATE = "<html><head><title>t</title></head><body>hi</body></html>\n"


@pytest.mark.unit
def test_wire_settings_adds_app_and_finder() -> None:
    out = wire_settings(SETTINGS)
    assert '"insight_ui_webmcp",' in out
    assert "insight_ui_webmcp.finders.CoreRuntimeFinder" in out
    assert "AppDirectoriesFinder" in out  # Django defaults spelled out


@pytest.mark.unit
def test_wire_settings_is_idempotent() -> None:
    once = wire_settings(SETTINGS)
    assert wire_settings(once) == once


@pytest.mark.unit
def test_wire_settings_handles_single_line_and_missing_trailing_comma() -> None:
    single_line = 'INSTALLED_APPS = ["django.contrib.staticfiles"]\n'
    out_single = wire_settings(single_line)
    ns: dict[str, object] = {}
    exec(compile(ast.parse(out_single), "<test>", "exec"), ns)
    assert ns["INSTALLED_APPS"] == ["django.contrib.staticfiles", "insight_ui_webmcp"]
    assert wire_settings(out_single) == out_single

    no_comma = (
        "INSTALLED_APPS = [\n"
        '    "django.contrib.contenttypes",\n'
        '    "django.contrib.staticfiles"\n'
        "]\n"
    )
    out_no_comma = wire_settings(no_comma)
    ns2: dict[str, object] = {}
    exec(compile(ast.parse(out_no_comma), "<test>", "exec"), ns2)
    assert ns2["INSTALLED_APPS"] == [
        "django.contrib.contenttypes",
        "django.contrib.staticfiles",
        "insight_ui_webmcp",
    ]
    assert wire_settings(out_no_comma) == out_no_comma

    empty_list = "INSTALLED_APPS = []\n"
    out_empty = wire_settings(empty_list)
    ns3: dict[str, object] = {}
    exec(compile(ast.parse(out_empty), "<test>", "exec"), ns3)
    assert ns3["INSTALLED_APPS"] == ["insight_ui_webmcp"]


@pytest.mark.unit
def test_wire_settings_ignores_comments_and_other_identifiers() -> None:
    source = (
        "# STATICFILES_FINDERS uses Django defaults\n"
        "# TODO: add insight_ui_webmcp.finders.CoreRuntimeFinder\n"
        'CUSTOM_STATICFILES_FINDERS = ["example.Finder"]\n'
        'INSTALLED_APPS = ["django.contrib.staticfiles"]\n'
    )
    out = wire_settings(source)
    ns: dict[str, object] = {}
    exec(compile(ast.parse(out), "<test>", "exec"), ns)
    assert ns["STATICFILES_FINDERS"] == [
        "django.contrib.staticfiles.finders.FileSystemFinder",
        "django.contrib.staticfiles.finders.AppDirectoriesFinder",
        "insight_ui_webmcp.finders.CoreRuntimeFinder",
    ]
    assert wire_settings(out) == out


@pytest.mark.unit
def test_wire_template_inserts_before_head_close() -> None:
    out = wire_template(TEMPLATE)
    assert "{% load webmcp_tags %}{% webmcp_assets %}" in out
    assert out.index("webmcp_assets") < out.index("</head>")
    assert wire_template(out) == out


@pytest.mark.integration
def test_template_path_is_deterministic(tmp_path: Path) -> None:
    (tmp_path / "b").mkdir()
    (tmp_path / "a").mkdir()
    (tmp_path / "b" / "base.html").write_text(TEMPLATE, encoding="utf-8")
    (tmp_path / "a" / "base.html").write_text(TEMPLATE, encoding="utf-8")
    shallow = tmp_path / "base.html"
    shallow.write_text(TEMPLATE, encoding="utf-8")
    with override_settings(
        TEMPLATES=[
            {"BACKEND": "django.template.backends.django.DjangoTemplates", "DIRS": [tmp_path]}
        ]
    ):
        assert _template_path(None) == shallow
    shallow.unlink()
    with override_settings(
        TEMPLATES=[
            {"BACKEND": "django.template.backends.django.DjangoTemplates", "DIRS": [tmp_path]}
        ]
    ):
        assert _template_path(None) == tmp_path / "a" / "base.html"


def _host(tmp_path: Path) -> tuple[Path, Path]:
    settings_path = tmp_path / "settings.py"
    settings_path.write_text(SETTINGS, encoding="utf-8")
    template_path = tmp_path / "base.html"
    template_path.write_text(TEMPLATE, encoding="utf-8")
    return settings_path, template_path


@pytest.mark.integration
def test_install_dry_run_writes_nothing(tmp_path: Path, capsys) -> None:
    settings_path, template_path = _host(tmp_path)
    call_command(
        "webmcp_install",
        "--settings-path",
        str(settings_path),
        "--template-path",
        str(template_path),
    )
    assert settings_path.read_text() == SETTINGS
    assert template_path.read_text() == TEMPLATE
    assert "Dry-run: no files written." in capsys.readouterr().out


@pytest.mark.integration
def test_install_yes_applies_and_second_run_is_noop(tmp_path: Path, capsys) -> None:
    settings_path, template_path = _host(tmp_path)
    args = ["--settings-path", str(settings_path), "--template-path", str(template_path), "--yes"]
    call_command("webmcp_install", *args)
    assert "insight_ui_webmcp" in settings_path.read_text()
    assert "webmcp_assets" in template_path.read_text()
    call_command("webmcp_install", *args)
    assert "Already wired; nothing to do." in capsys.readouterr().out
