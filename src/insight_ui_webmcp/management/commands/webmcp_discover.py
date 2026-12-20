"""Print tool candidates derived from the host's views/forms (issue #16)."""

from __future__ import annotations

import json

from django.core.management.base import BaseCommand

from insight_ui_webmcp.discovery import derive_tools


class Command(BaseCommand):
    help = (
        "Derive read-only tool candidates from named Django routes. "
        "Write tools stay disabled unless --enable-writes is passed."
    )

    def add_arguments(self, parser) -> None:
        parser.add_argument(
            "--enable-writes",
            action="store_true",
            help="Mark derived write tools enabled (default: disabled, review first).",
        )

    def handle(self, *args, **options) -> None:
        tools = derive_tools(enable_writes=options["enable_writes"])
        for tool in tools:
            state = "enabled" if tool["enabled"] else "DISABLED (write, needs review)"
            self.stdout.write(f"  - {tool['id']} [{tool['method']}] {state}")
        self.stdout.write(json.dumps({"tools": tools}, indent=2, ensure_ascii=False))
