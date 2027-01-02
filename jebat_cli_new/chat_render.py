"""Terminal rendering for completed assistant messages only, never piped responses."""
from __future__ import annotations

import io
import re
from pathlib import Path

from jebat_cli_new.theme import USE_COLOR


REFERENCE = re.compile(r'(?<![\w:/.-])((?:[\w.-]+/)*[\w-]+\.[\w-]+(?::\d+(?:-\d+)?)?)(?![\w/])')


def render_answer(text, width):
    from jebat_cli_new.workspace import safe_text
    clean = safe_text(text)
    if not re.search(r'(?m)^(?:#{1,6} |```|~~~|[-*] |\d+[.)] |\s*\||> )|`|\*\*|\[[^\]]+\]\(', clean):
        return ['  ' + line for line in clean.splitlines()]
    from rich.console import Console
    from rich.markdown import Markdown

    buf = io.StringIO()
    console = Console(file=buf, width=max(12, width - 4), force_terminal=USE_COLOR,
                      color_system='256' if USE_COLOR else None, highlight=False, legacy_windows=False)
    console.print(Markdown(clean, hyperlinks=False, justify='left'))
    return ['  ' + line.rstrip() for line in buf.getvalue().splitlines()]


def linked_row(row, handler, cache):
    for style, text in row:
        start = 0
        for match in REFERENCE.finditer(text):
            ref = match[1]
            file = ref.partition(':')[0]
            if file not in cache:
                path = Path(file)
                cache[file] = not any(part.startswith('.') or part == '..' for part in path.parts) and path.is_file()
            if not cache[file]:
                continue
            if match.start() > start:
                yield style, text[start:match.start()]
            yield style + ' underline class:action', ref, handler(ref)
            start = match.end()
        if start < len(text):
            yield style, text[start:]
