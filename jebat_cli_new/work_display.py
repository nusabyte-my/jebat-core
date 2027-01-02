"""Display metadata derived from actual calls, results and workspace snapshots."""
from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from jebat_cli_new.console_session import is_check
from jebat_cli_new.theme import _fit_label


@dataclass(frozen=True)
class Source:
    title: str
    url: str
    excerpt: str


def sources(data):
    from jebat_cli_new.tool_cards import display_text
    hits = data.get('results', [data])
    if not isinstance(hits, list):
        return
    for hit in hits:
        if not isinstance(hit, dict):
            continue
        url = hit.get('url')
        if not isinstance(url, str) or not url.startswith(('http://', 'https://')):
            continue
        try:
            host = urlsplit(url).hostname
        except ValueError:
            continue
        if not host:
            continue
        excerpt = hit.get('snippet') or hit.get('content') or hit.get('elements') or ''
        yield Source(display_text(hit.get('title') or host).split('\n')[0][:240],
                     display_text(url).split('\n')[0][:2048], display_text(excerpt)[:4000])


class ActionRow(list):
    """Keep click targets separate from untrusted display text."""

    def __init__(self, fragments, actions):
        super().__init__(fragments)
        self.actions = actions


class TestProgress:
    def __init__(self):
        self.counts = {}

    def feed(self, line):
        line = re.sub(r'\x1b\[[0-9;]*m', '', line)
        if found := re.findall(r'\b(\d{1,9}) (passed|failed|skipped|errors?)\b', line, re.I):
            for value, kind in found:
                self.counts[kind.lower().removesuffix('s')] = int(value)
            return
        if match := re.search(r'::\S+\s+(PASSED|FAILED|SKIPPED|ERROR)\b', line):
            self.add(match[1].lower())
        elif match := re.fullmatch(r'([.FsExX]+)\s*(?:\[\s*\d+%\])?', line.strip()):
            for mark, kind in (('.', 'passed'), ('F', 'failed'), ('s', 'skipped'), ('E', 'error')):
                if count := match[1].count(mark):
                    self.add(kind, count)

    def add(self, key, amount=1):
        self.counts[key] = self.counts.get(key, 0) + amount

    def summary(self):
        if not self.counts:
            return ''
        kinds = ['passed', 'failed', 'skipped']
        if self.counts.get('error'):
            kinds.append('error')
        return ' · '.join(f'{self.counts.get(k, 0)} {k}' for k in kinds)


FRAMES = {'Researching': '◐◓◑◒', 'Searching': '◐◓◑◒', 'Editing': '▁▃▅▇▅▃',
          'Coding': '▁▃▅▇▅▃', 'Testing': '◴◷◶◵', 'Committing': '◇◈◆◈', 'Pushing': '◇◈◆◈'}


def phase(name, command):
    if name in ('terminal', 'shell_exec'):
        if is_check(command):
            return 'Testing'
        git = re.match(r'^\s*git\s+(commit|push)\b', command)
        if git:
            return 'Committing' if git[1] == 'commit' else 'Pushing'
        return 'Running command'
    if name in ('read_file', 'file_read'):
        return 'Reading'
    if name in ('write_file', 'file_write', 'file_patch', 'patch'):
        return 'Editing'
    if name in ('search_web', 'web_search', 'web_extract', 'web_fetch', 'browser_navigate', 'browser_snapshot'):
        return 'Researching'
    if name in ('search_files', 'file_search', 'find_code'):
        return 'Searching'
    return {'execute_code': 'Coding', 'git_commit': 'Committing', 'git_push': 'Pushing',
            'list_dir': 'Listing', 'mcp_call': 'Calling MCP'}.get(name, 'Working')


def describe(name, source, label):
    activity = phase(name, source)
    reason = {'Searching': 'Locate matching code', 'Reading': 'Inspect file contents',
              'Editing': 'Apply file changes', 'Testing': 'Verify the changes',
              'Researching': 'Check source material', 'Committing': 'Record staged changes',
              'Pushing': 'Publish commits', 'Coding': 'Run Python code',
              'Listing': 'Inspect directory contents', 'Calling MCP': 'Request tool results',
              'Running command': 'Run a shell command'}.get(activity)
    if not reason:
        return ''
    target = label.partition('  ')[2]
    return reason + (' · ' + _fit_label(target, 120) if target and not source else '')


def first_change(text):
    if not text.startswith('--- before\n+++ after\n'):
        return None
    lines = iter(text.splitlines())
    next(lines)
    next(lines)
    match = re.match(r'@@ -\d+(?:,\d+)? \+(\d+)', next(lines, ''))
    if match:
        line = int(match[1])
        for row in lines:
            if row.startswith(('+', '-')):
                return max(1, line)
            line += 1
    return None
