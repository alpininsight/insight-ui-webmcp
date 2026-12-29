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


def _find_setting_node(
    tree: ast.Module, name: str
) -> ast.Assign | ast.AnnAssign | ast.AugAssign | None:
    """Return the first top-level assignment to *name* in *tree*."""
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == name for t in node.targets
        ):
            return node
        if (
            isinstance(node, ast.AnnAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == name
            and node.value is not None
        ):
            return node
        if (
            isinstance(node, ast.AugAssign)
            and isinstance(node.target, ast.Name)
            and node.target.id == name
        ):
            return node
    return None


def _line_byte_offsets(source_bytes: bytes) -> list[int]:
    offsets = [0]
    for line in source_bytes.splitlines(keepends=True):
        offsets.append(offsets[-1] + len(line))
    return offsets


def _byte_offset(offsets: list[int], lineno: int, col_offset: int) -> int:
    return offsets[lineno - 1] + col_offset


def _insert_into_list(source: str, name: str, entry: str) -> str:
    """Insert *entry* into the ``NAME = [...]`` assignment, or append the setting."""
    tree = ast.parse(source)
    node = _find_setting_node(tree, name)
    if node is None:
        suffix = "" if source.endswith("\n") else "\n"
        return f'{source}{suffix}\n{name} = [\n    "{entry}",\n]\n'
    if isinstance(node, ast.AugAssign) or not isinstance(node.value, (ast.List, ast.Tuple)):
        raise ValueError(f"{name} is not a list literal; edit it manually")
    seq = node.value
    values = [
        elt.value
        for elt in seq.elts
        if isinstance(elt, ast.Constant) and isinstance(elt.value, str)
    ]
    if entry in values:
        return source

    source_bytes = source.encode("utf-8")
    offsets = _line_byte_offsets(source_bytes)
    open_pos = _byte_offset(offsets, seq.lineno, seq.col_offset)
    end_pos = _byte_offset(offsets, seq.end_lineno, seq.end_col_offset)

    if not seq.elts:
        open_ch, close_ch = ("(", ")") if isinstance(seq, ast.Tuple) else ("[", "]")
        replacement = f'{open_ch}\n    "{entry}",\n{close_ch}'.encode()
        return (source_bytes[:open_pos] + replacement + source_bytes[end_pos:]).decode("utf-8")

    last = seq.elts[-1]
    last_end = _byte_offset(offsets, last.end_lineno, last.end_col_offset)
    close_pos = end_pos - 1
    between = source_bytes[last_end:close_pos]
    has_trailing_comma = b"," in re.sub(rb"#[^\r\n]*", b"", between)

    if seq.lineno == seq.end_lineno:
        if has_trailing_comma:
            comma_pos = last_end + between.index(b",") + 1
            insertion = f' "{entry}",'.encode()
            updated = source_bytes[:comma_pos] + insertion + source_bytes[comma_pos:]
        else:
            insertion = f', "{entry}"'.encode()
            updated = source_bytes[:last_end] + insertion + source_bytes[last_end:]
        return updated.decode("utf-8")

    indent = " " * last.col_offset
    if last.end_lineno == seq.end_lineno:
        if has_trailing_comma:
            comma_pos = last_end + between.index(b",") + 1
            insertion = f'\n{indent}"{entry}",\n'.encode()
            updated = source_bytes[:comma_pos] + insertion + source_bytes[comma_pos:]
        else:
            insertion = f',\n{indent}"{entry}",\n'.encode()
            updated = source_bytes[:last_end] + insertion + source_bytes[last_end:]
        return updated.decode("utf-8")

    next_line_pos = offsets[last.end_lineno]
    new_line = f'{indent}"{entry}",\n'.encode()
    if has_trailing_comma:
        updated = source_bytes[:next_line_pos] + new_line + source_bytes[next_line_pos:]
    else:
        updated = (
            source_bytes[:last_end]
            + b","
            + source_bytes[last_end:next_line_pos]
            + new_line
            + source_bytes[next_line_pos:]
        )
    return updated.decode("utf-8")


def wire_settings(source: str) -> str:
    """Add the app and the staticfiles finder to a settings module's source."""
    source = _insert_into_list(source, "INSTALLED_APPS", APP_ENTRY)
    tree = ast.parse(source)
    if _find_setting_node(tree, "STATICFILES_FINDERS") is None:
        # No explicit finders: Django's defaults plus ours, spelled out so
        # the host keeps FileSystemFinder/AppDirectoriesFinder behaviour.
        suffix = "" if source.endswith("\n") else "\n"
        return (
            f"{source}{suffix}\nSTATICFILES_FINDERS = [\n"
            '    "django.contrib.staticfiles.finders.FileSystemFinder",\n'
            '    "django.contrib.staticfiles.finders.AppDirectoriesFinder",\n'
            f'    "{FINDER_ENTRY}",\n]\n'
        )
    return _insert_into_list(source, "STATICFILES_FINDERS", FINDER_ENTRY)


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
