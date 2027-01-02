"""In-memory console state. Only explicitly starred shortcuts are profile settings."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from collections import Counter

from jebat_cli_new.workspace import atomic_file, safe_text


SHORTCUTS = {
    'Composer': [('Ctrl+Space', 'Suggest actions or complete a command or file'), ('Tab', 'Complete a word or selection'),
                 ('Alt+Enter', 'New line'), ('Ctrl+Y', 'Copy last reply'), ('F2', 'Inspect pasted text'),
                 ('Alt+Q', 'Queue · Enter edit, Ctrl+↑↓ reorder, Delete remove'), ('F4', 'Switch chat agent')],
    'Navigate': [('F1', 'Search shortcuts'), ('Ctrl+K', 'Search files, commands and sessions'),
                 ('Ctrl+P', 'Commands'), ('Ctrl+R', 'History'), ('Ctrl+B', 'Toggle sidebar'),
                 ('PgUp/PgDn', 'Scroll'), ('Ctrl+End', 'Follow live output'), ('Ctrl+O', 'Tool output'),
                 ('Ctrl+C', 'Cancel a turn or close at idle'), ('Ctrl+F', 'Pin or unpin a command or skill in search')],
    'Inspect': [('Alt+D / Ctrl+G', 'Review changes and hunks'), ('Ctrl+Z', 'Undo last edit after confirmation'),
                ('Alt+T / Ctrl+T', 'Tasks'), ('Alt+M', 'MCP servers'), ('Alt+S', 'Skills'), ('Alt+A', 'Pendekar board'),
                ('Alt+F', 'Fork conversation'), ('Alt+P', 'Pencak evidence'), ('Alt+L', 'Timeline'),
                ('Alt+U', 'Research sources · Enter preview · ←→ previous/next'),
                ('Alt+W', 'Workspace pulse'), ('Alt+I', 'Model and context'), ('Alt+R', 'Recalled memory')],
}


class Composer:
    def __init__(self, home):
        self.path = home / 'favorites.json'
        self.pastes = {}
        self.drafts = []
        self.favorites = set()
        try:
            values = json.loads(self.path.read_text(encoding='utf-8'))
            if isinstance(values, list):
                self.favorites.update(s for s in values if isinstance(s, str))
        except (ValueError, OSError):
            pass

    def toggle(self, name):
        updated = self.favorites ^ {name}
        atomic_file(self.path, json.dumps(sorted(updated)).encode())
        self.favorites.clear()
        self.favorites.update(updated)

    def protect(self, text):
        if text.strip() and text not in self.drafts:
            self.drafts.append(text)

    def paste(self, text):
        text = text.replace('\r\n', '\n').replace('\r', '\n')
        lines = text.count('\n') + 1
        if lines < 9 and len(text) < 600:
            return text
        from secrets import token_hex
        key = f'[Paste {token_hex(4)} · {lines} lines · F2]'
        self.pastes[key] = text
        return key

    def expand(self, text):
        if not self.pastes or '[Paste ' not in text:
            return text
        return re.sub(r'\[Paste [0-9a-f]{8} · \d+ lines · F2\]', lambda m: self.pastes.get(m[0], m[0]), text)


def copy_reply(messages):
    from jebat_cli_new.live_console import clean_reply
    reply = next((m.content for m in reversed(messages) if m.role == 'assistant'), '')
    if not reply:
        return 'No reply to copy.'
    if sys.platform == 'darwin':
        commands = [['pbcopy']]
    elif os.name == 'nt':
        commands = [['clip.exe']]
    else:
        commands = [['wl-copy']] if os.getenv('WAYLAND_DISPLAY') else []
        commands.extend([['xclip', '-selection', 'clipboard'], ['xsel', '--clipboard', '--input']])
    for cmd in commands:
        if not shutil.which(cmd[0]):
            continue
        try:
            result = subprocess.run(cmd, input=clean_reply(reply), text=True, timeout=2,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if not result.returncode:
                return 'Reply copied.'
        except (OSError, subprocess.TimeoutExpired):
            continue
    return 'Clipboard unavailable. Select the reply to copy it.'


def recovery_hint(error):
    text = error.casefold()
    if re.search(r'\b429\b|rate.limit|quota|too many requests', text):
        return 'Rate limit', 'Wait for the provider reset or switch models with /model.', '/model'
    if re.search(r'\b(401|403)\b|unauthori[sz]ed|invalid.api.key|authentication|expired.token', text):
        return 'Authentication', 'Check the account and refresh provider credentials in /provider.', '/provider'
    if re.search(r'\b50[0234]\b|network|timed? ?out|connection|dns|unreachable|refused', text):
        return 'Network', 'Check connectivity and the endpoint with /providers before retrying.', '/providers'
    if re.search(r'config|no provider|missing.api.key|unknown model|model.not.found|\b404\b', text):
        return 'Configuration', 'Choose an available provider and model with /provider.', '/provider'
    return 'Request failed', 'Inspect the failure before retrying.', '/failure'


class Usage:
    def __init__(self):
        self.tokens = Counter()
        self.missing = Counter()
        self.context = {}

    def add(self, response, cfg, model):
        key = (getattr(response, 'provider', '') or getattr(cfg, 'id', 'unknown'), model)
        self.tokens[key] += response.tokens_used
        if not response.tokens_used:
            self.missing[key] += 1

    def rows(self):
        from jebat_cli_new import jebat as cli
        catalog = {row[0].casefold(): row[4:6] for values in cli.MODEL_CATALOG.values() for row in values if len(row) >= 7}
        yield 'Chat requests this session · includes tool rounds and fallback models'
        if not self.tokens:
            yield 'No usage yet.'
        for key, tokens in self.tokens.items():
            provider, model = key
            rates = catalog.get(model.casefold())
            price = 'price unknown'
            if tokens and rates and all(isinstance(x, (float, int)) and x >= 0 for x in rates):
                lo, hi = sorted(rates)
                price = f'est. ${lo*tokens/1e6:.5f}–${hi*tokens/1e6:.5f}'
            missing = f' · {self.missing[key]} unmetered' if self.missing[key] else ''
            yield f'{safe_text(provider)} / {safe_text(model)} · {tokens:,} tokens · {price}{missing}'
        yield 'Token counts from adapters may be estimated. Range uses input/output list rates, not an invoice.'


def is_check(command):
    if re.search(r'[;&|`\n]|\$\(', command):
        return False
    return bool(re.match(r'^\s*(?:uv run |npx )?(?:[\w./-]*/)?(?:python[\d.]* -m )?'
                         r'(?:pytest|jest|vitest|unittest|ruff check|eslint|tsc|mypy|rspec|'
                         r'(?:npm|cargo|go|bun|pnpm|yarn) (?:run )?test)(?:\s|$)', command))


def completion_report(activity, result, failed, paused):
    done, verified, skipped, blocked = [], [], [], []
    for entry in getattr(result, 'tool_log', ()):
        name, output = entry['tool'], entry['out']
        if entry['ok']:
            done.append(name)
            command = str((entry.get('args') or {}).get('command', ''))
            if name in ('terminal', 'shell_exec') and is_check(command):
                verified.append(safe_text(command)[:140])
        elif re.search(r'blocked by|denied|cancelled|not allowed|rejected', output, re.I):
            skipped.append(name)
        else:
            blocked.append(name)
    if failed:
        blocked.append('provider request')
    if paused:
        blocked.append('paused · /more')
    pending = len(activity.tasks) - len(activity.finished)
    if pending:
        skipped.append(f'{pending} unstarted')
    def counts(names):
        return ', '.join(f'{key} ×{count}' if count > 1 else key for key, count in Counter(names).items())
    return [('Completed', counts(done) or ('reply' if not failed and not paused else 'none')),
            ('Verified', '; '.join(verified) or 'no successful checks observed'),
            ('Skipped', counts(skipped) or 'none observed'), ('Blocked', counts(blocked) or 'none observed')]
