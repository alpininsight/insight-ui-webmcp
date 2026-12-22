"""Idempotent host wiring for ``webmcp_install`` (issue #14).

Pure text transforms so the command can show a diff before writing and so
the logic is unit-testable without a host project. Each transform returns
the new text, or the unchanged text when the wiring is already present.
"""

from __future__ import annotations

import ast
import difflib
import re
from pathlib import Path

APP_ENTRY = "insight_ui_webmcp"
FINDER_ENTRY = "insight_ui_webmcp.finders.CoreRuntimeFinder"
TEMPLATE_SNIPPET = "{% load webmcp_tags %}{% webmcp_assets %}"


def _list_assignment_span(source: str, name: str) -> tuple[int, int, list[str]] | None:
    """Return (start, end, string values) of ``NAME = [...]`` in *source*."""
    tree = ast.parse(source)
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        if not any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            continue
        if not isinstance(node.value, (ast.List, ast.Tuple)):
            return None
        values = [
            elt.value
            for elt in node.value.elts
            if isinstance(elt, ast.Constant) and isinstance(elt.value, str)
        ]
        return node.value.col_offset, node.value.end_col_offset, values
    return None


def _insert_into_list(source: str, name: str, entry: str) -> str:
    """Insert *entry* into the ``NAME = [...]`` assignment, or append the setting."""
    lines = source.splitlines(keepends=True)
    tree = ast.parse(source)
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        if not any(isinstance(t, ast.Name) and t.id == name for t in node.targets):
            continue
        if not isinstance(node.value, (ast.List, ast.Tuple)):
            raise ValueError(f"{name} is not a list literal; edit it manually")
        values = [
            elt.value
            for elt in node.value.elts
            if isinstance(elt, ast.Constant) and isinstance(elt.value, str)
        ]
        if entry in values:
            return source
        if node.value.elts:
            last = node.value.elts[-1]
            indent = " " * (last.col_offset)
            lines.insert(last.end_lineno, f'{indent}"{entry}",\n')
        else:  # empty list on one line: NAME = []
            line = lines[node.lineno - 1]
            lines[node.lineno - 1] = re.sub(r"\[\s*\]", f'[\n    "{entry}",\n]', line, count=1)
        return "".join(lines)
    suffix = "" if source.endswith("\n") else "\n"
    return f'{source}{suffix}\n{name} = [\n    "{entry}",\n]\n'


def wire_settings(source: str) -> str:
    """Add the app and the staticfiles finder to a settings module's source."""
    source = _insert_into_list(source, "INSTALLED_APPS", APP_ENTRY)
    if FINDER_ENTRY not in source:
        if _list_assignment_span(source, "STATICFILES_FINDERS") is None and (
            "STATICFILES_FINDERS" not in source
        ):
            # No explicit finders: Django's defaults plus ours, spelled out so
            # the host keeps FileSystemFinder/AppDirectoriesFinder behaviour.
            suffix = "" if source.endswith("\n") else "\n"
            source = (
                f"{source}{suffix}\nSTATICFILES_FINDERS = [\n"
                '    "django.contrib.staticfiles.finders.FileSystemFinder",\n'
                '    "django.contrib.staticfiles.finders.AppDirectoriesFinder",\n'
                f'    "{FINDER_ENTRY}",\n]\n'
            )
        else:
            source = _insert_into_list(source, "STATICFILES_FINDERS", FINDER_ENTRY)
    return source


def wire_template(source: str) -> str:
    """Insert the assets tag before ``</head>`` (fallback ``</body>``)."""
    if "webmcp_assets" in source:
        return source
    for closing in ("</head>", "</body>"):
        if closing in source:
            return source.replace(closing, f"    {TEMPLATE_SNIPPET}\n{closing}", 1)
    return source.rstrip() + f"\n{TEMPLATE_SNIPPET}\n"


def unified_diff(path: Path, before: str, after: str) -> str:
    return "".join(
        difflib.unified_diff(
            before.splitlines(keepends=True),
            after.splitlines(keepends=True),
            fromfile=str(path),
            tofile=f"{path} (webmcp_install)",
        )
    )
