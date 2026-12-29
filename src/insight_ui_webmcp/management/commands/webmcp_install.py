"""Wire a host project for WebMCP in one command (issue #14).

Dry-run by default: prints the diff for the settings module and the base
template and writes nothing. ``--yes`` applies the changes. Idempotent:
already-wired files are left untouched.
"""

from __future__ import annotations

import importlib
import os
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError

from insight_ui_webmcp.installer import unified_diff, wire_settings, wire_template


def _settings_path(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit)
    module_name = os.environ.get("DJANGO_SETTINGS_MODULE") or settings.SETTINGS_MODULE
    if not module_name:
        raise CommandError("No settings module known; pass --settings PATH.")
    module = importlib.import_module(module_name)
    if not getattr(module, "__file__", None):
        raise CommandError(
            f"Cannot locate settings file for {module_name!r}; pass --settings-path."
        )
    return Path(module.__file__)


def _sorted_candidates(paths) -> list[Path]:
    return sorted(paths, key=lambda p: (len(p.parts), p.as_posix()))


def _template_path(explicit: str | None) -> Path | None:
    if explicit:
        return Path(explicit)
    candidates: list[Path] = []
    for engine in getattr(settings, "TEMPLATES", []):
        for directory in engine.get("DIRS", []):
            candidates.extend(_sorted_candidates(Path(directory).rglob("base.html")))
    candidates.extend(_sorted_candidates(Path.cwd().rglob("templates/**/base.html")))
    return candidates[0] if candidates else None


class Command(BaseCommand):
    help = (
        "Wire INSTALLED_APPS, STATICFILES_FINDERS and the base template for "
        "WebMCP. Dry-run by default; pass --yes to apply."
    )

    def add_arguments(self, parser) -> None:
        parser.add_argument("--settings-path", help="Path to the host settings module.")
        parser.add_argument("--template-path", help="Path to the host base template.")
        parser.add_argument(
            "--yes", action="store_true", help="Apply the changes (default: dry-run)."
        )

    def handle(self, *args, **options) -> None:
        plan: list[tuple[Path, str, str]] = []

        settings_path = _settings_path(options["settings_path"])
        if not settings_path.exists():
            raise CommandError(f"Settings file not found: {settings_path}")
        before = settings_path.read_text(encoding="utf-8")
        try:
            after = wire_settings(before)
        except (SyntaxError, ValueError) as exc:
            raise CommandError(f"Cannot edit {settings_path}: {exc}") from exc
        plan.append((settings_path, before, after))

        template_path = _template_path(options["template_path"])
        if template_path is None:
            self.stdout.write(
                self.style.WARNING(
                    "No base.html found; add {% load webmcp_tags %}{% webmcp_assets %} "
                    "to your base template manually or pass --template-path."
                )
            )
        elif not template_path.exists():
            raise CommandError(f"Template file not found: {template_path}")
        else:
            before = template_path.read_text(encoding="utf-8")
            plan.append((template_path, before, wire_template(before)))

        changed = [(p, b, a) for p, b, a in plan if b != a]
        if not changed:
            self.stdout.write(self.style.SUCCESS("Already wired; nothing to do."))
            return
        for path, before, after in changed:
            self.stdout.write(unified_diff(path, before, after))

        if not options["yes"]:
            self.stdout.write(self.style.WARNING("Dry-run: no files written. Pass --yes to apply."))
            return

        for path, _before, after in changed:
            path.write_text(after, encoding="utf-8")
            self.stdout.write(self.style.SUCCESS(f"Updated {path}"))

        self.stdout.write("Running system checks against the currently loaded settings...")
        call_command("check")
        self.stdout.write(
            "Restart Django so the edited settings take effect, then run "
            "webmcp_prepare to create the manifest."
        )
