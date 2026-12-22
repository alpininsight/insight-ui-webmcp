"""webmcp_install wiring (issue #14): dry-run, apply, idempotence."""

from __future__ import annotations

from pathlib import Path

import pytest
from django.core.management import call_command

from insight_ui_webmcp.installer import wire_settings, wire_template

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
def test_wire_template_inserts_before_head_close() -> None:
    out = wire_template(TEMPLATE)
    assert "{% load webmcp_tags %}{% webmcp_assets %}" in out
    assert out.index("webmcp_assets") < out.index("</head>")
    assert wire_template(out) == out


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
