"""Rank local source lines by query term coverage, with file context as a tie breaker."""
from __future__ import annotations

import heapq
import re
import time
from pathlib import Path

from jebat_cli_new.workspace import safe_text

DEFINITION = {
    'name': 'find_code',
    'description': 'Find relevant project code by keywords. Returns ranked paths, line numbers and snippets.',
    'parameters': {'type': 'object', 'properties': {'query': {'type': 'string', 'maxLength': 256}},
                   'required': ['query'], 'additionalProperties': False},
}


def search(query):
    from jebat_cli_new.command_palette import _project_files
    from jebat_cli_new.theme import _fit_label

    if not isinstance(query, str) or len(query) > 256:
        return 'Error: enter up to 256 characters.'
    words = set(re.findall(r'[^\W_]+', query.casefold())) - {'the', 'and', 'for', 'with', 'where', 'how', 'does', 'that', 'this'}
    if not words:
        return 'Error: enter project search terms.'
    started = time.monotonic()
    root = Path.cwd()
    files = _project_files(root, limit=20000)
    terms = re.compile(r'[^\W_]+')
    def overlap(text):
        return words.intersection(terms.findall(text.casefold()))

    paths = sorted(files, key=lambda path: -len(overlap(str(path.relative_to(root)))))
    hits = []
    scanned = size = 0
    partial = len(files) == 20000
    for path in paths:
        if scanned >= 1200 or size >= 12 * 1024 * 1024:
            partial = True
            break
        relative = path.relative_to(root)
        if (any(part.startswith('.') or part in ('node_modules', 'dist', 'venv', '__pycache__') for part in relative.parts)
                or path.suffix.lower() not in {'.py', '.ts', '.js', '.tsx', '.jsx', '.md', '.rs', '.go', '.java', '.c', '.cpp', '.h',
                                               '.cs', '.rb', '.sh', '.php', '.css', '.html', '.vue', '.svelte', '.kt', '.swift', '.lua'}):
            continue
        try:
            if path.is_symlink() or not path.is_file() or not path.resolve().is_relative_to(root):
                continue
            with path.open('rb') as stream:
                data = stream.read(192 * 1024)
            size += len(data)
            if b'\0' in data:
                continue
        except OSError:
            continue
        scanned += 1
        partial |= len(data) == 192 * 1024
        lines = data.decode('utf-8', 'replace').splitlines()
        context = overlap(str(relative))
        best = 0
        for number, line in enumerate(lines, 1):
            matched = overlap(line[:1200])
            if not matched:
                continue
            weight = 4 * len(matched) + len(context - matched)
            if weight > best:
                best, pos, snippet = weight, number, line.strip()
                if best == 4 * len(words):
                    break
        if best:
            hits.append((best, str(relative), pos, snippet))
    elapsed = time.monotonic() - started
    report = [f'{len(hits)} hits · {scanned} files read · {elapsed:.2f}s' + (' · partial scan' if partial else '')]
    for weight, path, line, snippet in heapq.nlargest(8, hits, key=lambda row: row[0]):
        score = weight / (4 * len(words))
        report.append(f'{score:.2f} {safe_text(path)}:{line}')
        report.append('  ' + _fit_label(safe_text(snippet), 180))
    return '\n'.join(report)
