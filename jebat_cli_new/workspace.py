"""Local session journal, tool observations and per-file review for the interactive console."""
from __future__ import annotations

import difflib
import hashlib
import json
import os
import re
import subprocess
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from jebat.repl.redact import redact


def safe_text(text):
    return re.sub(r'[\x00-\x08\x0b-\x1f\x7f-\x9f]', '', redact(str(text)))


def atomic_file(path, data, mode=0o600):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        tmp = Path(stream.name)
        try:
            stream.write(data)
            stream.close()
            tmp.chmod(mode)
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


class Recovery:
    """Each console owns its own journal; never overwrite another open session."""

    def __init__(self, home, enabled):
        self.enabled = enabled
        key = hashlib.sha256(os.fsencode(Path.cwd())).hexdigest()[:20]
        self.root = home / 'recovery' / key
        self.path = self.root / f'{time.time_ns()}-{os.getpid()}.json'
        self.previous = None
        self.pending = ''
        if enabled:
            for path in sorted(self.root.glob('*.json'), reverse=True):
                try:
                    pid = int(path.stem.split('-')[-1])
                    if pid > 0 and path != self.path:
                        os.kill(pid, 0)
                except ProcessLookupError:
                    self.previous = path
                    break
                except (OSError, ValueError, OverflowError):
                    continue

    def save(self, agent, events, pending=''):
        if not self.enabled:
            return
        data = dict(messages=[(m.role, safe_text(m.content)) for m in agent.messages],
                    events=events, pending=safe_text(pending))
        atomic_file(self.path, json.dumps(data, ensure_ascii=False).encode())
        self.pending = pending

    def restore(self, agent):
        from jebat_cli_new.jebat import AgentMessage
        path = self.path if self.pending else self.previous
        if not path:
            raise ValueError('No interrupted work for this project.')
        data = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(data, dict) or not all(isinstance(data.get(k), list) for k in ('messages', 'events')):
            raise ValueError('Invalid recovery file.')
        for key in ('messages', 'events'):
            if any(not isinstance(row, list) or len(row) != 2 or not all(isinstance(s, str) for s in row)
                   for row in data[key]):
                raise ValueError('Invalid recovery entry.')
        pending = data.get('pending', '')
        if not isinstance(pending, str):
            raise ValueError('Invalid unfinished task.')
        if any(role not in ('user', 'assistant', 'system') for role, _ in data['messages']):
            raise ValueError('Invalid recovery role.')
        previous = agent.messages
        agent.messages = [AgentMessage(role, text) for role, text in data['messages']]
        try:
            self.save(agent, data['events'], pending)
        except OSError:
            agent.messages = previous
            raise
        if path != self.path:
            path.unlink(missing_ok=True)
            self.previous = None
        return data['events'], pending

    def close(self):
        if self.enabled and not self.pending:
            self.path.unlink(missing_ok=True)


@dataclass
class Change:
    path: Path
    before: bytes | None
    after: bytes
    accepted: bool = False

    def diff(self):
        old = (self.before or b'').decode('utf-8', 'replace').splitlines()
        new = self.after.decode('utf-8', 'replace').splitlines()
        return '\n'.join(difflib.unified_diff(old, new, 'before', 'after', lineterm='')) or 'No text changes.'

    def hunks(self):
        if self.before is None or b'\0' in self.before or b'\0' in self.after:
            return
        old, new = self.before.splitlines(True), self.after.splitlines(True)
        for group in difflib.SequenceMatcher(None, old, new).get_grouped_opcodes(3):
            _, a, _, b, _ = group[0]
            _, _, c, _, d = group[-1]
            lines = [f'@@ -{a+1},{c-a} +{b+1},{d-b} @@']
            for op, i, j, k, l in group:
                if op != 'insert':
                    lines.extend((' ' if op == 'equal' else '-') + repr_line(s) for s in old[i:j])
                if op in ('insert', 'replace'):
                    lines.extend('+' + repr_line(s) for s in new[k:l])
            yield (a, c, b, d), '\n'.join(lines)

    def verify(self):
        if (self.path.resolve() != self.path or self.path.is_symlink() or not self.path.is_file()
                or self.path.read_bytes() != self.after):
            raise ValueError('File changed outside this edit. No changes applied.')


def repr_line(line):
    text = line.decode('utf-8', 'replace')
    return text.removesuffix('\n').replace('\r', '\\r') + ('' if text.endswith('\n') else ' [no newline]')


class Workspace:
    def __init__(self, home):
        self.home = home
        self.root = Path.cwd().resolve()
        self.changes = {}
        self.edits = []
        self.events = []
        self.diagnostics = []
        self.tests = []
        self.git = None
        self.phase = ''
        self.speed = ''
        self.recalled = {}
        self.usage = ''
        self.test_file = home / 'checks' / (hashlib.sha256(os.fsencode(self.root)).hexdigest()[:20] + '.json')
        self.persist_checks = False
        self.recent_failure = ''

    def load_checks(self):
        self.persist_checks = True
        try:
            result = json.loads(self.test_file.read_text(encoding='utf-8'))
            if isinstance(result, str):
                self.recent_failure = safe_text(result)[:120]
        except (ValueError, OSError):
            pass


    def record(self, kind, text):
        self.events.append((kind, safe_text(text)[:4000]))
        if len(self.events) > 300:
            for i, (event, _) in enumerate(self.events):
                if event != 'Decision':
                    del self.events[i]
                    break

    def decisions(self):
        return [text for kind, text in self.events if kind == 'Decision']

    def snapshot(self, name, args):
        if name not in ('write_file', 'file_write', 'file_patch', 'patch') or not isinstance(args, dict):
            return None
        raw = args.get('path') or args.get('filename')
        if not isinstance(raw, str) or not raw:
            return None
        try:
            path = Path(raw).absolute()
            if path.resolve() != path or not path.is_relative_to(self.root) or '.git' in path.parts:
                return None
            if path.exists() and (not path.is_file() or path.stat().st_size > 2_000_000):
                return None
            return path, path.read_bytes() if path.exists() else None
        except (OSError, ValueError, RuntimeError):
            return None

    def observe(self, name, args, output, ok, snapshot):
        if snapshot and ok:
            path, before = snapshot
            now = self.snapshot(name, args)
            if now and now[0] == path and now[1] is not None and now[1] != before:
                previous = self.changes.get(path)
                if previous and previous.after != before:
                    self._forget_edits(path)
                    previous = None
                edit = Change(path, before, now[1])
                self.edits.append((edit, previous))
                del self.edits[:-20]
                change = self.changes[path] = (
                    Change(path, previous.before, edit.after) if previous and not previous.accepted else edit)
                diff = change.diff()
                lines = diff.splitlines()[2:]
                added = sum(line.startswith('+') for line in lines)
                removed = sum(line.startswith('-') for line in lines)
                count = f'+{added} −{removed}' if lines else 'line endings only'
                self.record('Edit', f'{path.relative_to(self.root)} · {count}\n{diff}')
                return diff if change is edit else edit.diff()
        if name not in ('terminal', 'shell_exec') or not isinstance(args, dict):
            return
        command = str(args.get('command', ''))
        from jebat_cli_new.console_session import is_check
        if is_check(command):
            results = re.findall(r'\b\d+ (?:passed|failed|skipped|errors?)\b', output[-1024:])
            summary = ', '.join(results[-4:])
            self.tests.append(safe_text(('✓ ' if ok else '✗ ') + (summary or command))[:200])
            del self.tests[:-10]
            self.recent_failure = '' if ok else summary or 'Test command failed'
            if self.persist_checks:
                try:
                    atomic_file(self.test_file, json.dumps(self.recent_failure).encode())
                except OSError:
                    self.record('Warning', 'Could not save test status.')
        if not ok or re.search(r'\b(lint|ruff|eslint|tsc|mypy|pyright|clippy)\b', command):
            found = [safe_text(line)[:220] for line in output.splitlines() if re.search(r'error|warning|failed|:\d+:\d+', line, re.I)]
            if not ok and not found:
                found = [safe_text(f'Failed: {command}')[:220]]
            self.diagnostics.extend(found[-10:])
            del self.diagnostics[:-20]

    def _forget_edits(self, path):
        self.edits = [pair for pair in self.edits if pair[0].path != path]

    def undo_edit(self, confirm):
        if not self.edits:
            return 'No session edit to undo.'
        edit, previous = self.edits[-1]
        edit.verify()
        label = safe_text(edit.path.relative_to(self.root))
        if not confirm(f'Undo last edit to {label}?'):
            return 'Kept this edit.'
        backup = self._restore(edit)
        self.edits.pop()
        if previous is None:
            del self.changes[edit.path]
        else:
            self.changes[edit.path] = previous
        self.record('Undo', f'{label}\nBackup: {backup}')
        return f'Undid last edit to {label}. Backup: {backup}'

    def _restore(self, change):
        path = change.path
        backup = self.home / 'rejected' / f'{time.time_ns()}-{path.name}'
        atomic_file(backup, change.after)
        change.verify()
        if change.before is None:
            path.unlink()
        else:
            atomic_file(path, change.before, path.stat().st_mode & 0o777)
        return backup

    def review_hunk(self, change, span, reject=False):
        path = change.path
        if self.changes.get(path) is not change or change.accepted:
            raise ValueError('Review changed. Reopen /review.')
        change.verify()
        old, new = change.before.splitlines(True), change.after.splitlines(True)
        a, c, b, d = span
        if reject:
            new[b:d] = old[a:c]
            updated = Change(path, change.before, b''.join(new))
            backup = self._restore(Change(path, updated.after, change.after))
            message = f'Restored hunk. Backup: {backup}'
        else:
            old[a:c] = new[b:d]
            updated = Change(path, b''.join(old), change.after)
            message = 'Kept hunk. Git index unchanged.'
        self._forget_edits(path)
        updated.accepted = updated.before == updated.after
        self.changes[path] = updated
        self.record('Review', f'{path}\n{message}')
        return message

    def review(self, path, reject=False):
        change = self.changes[path]
        change.verify()
        if change.accepted:
            raise ValueError('This edit was already accepted.')
        if not reject:
            change.accepted = True
            self.record('Accepted', str(path))
            return 'Kept this edit. Git index unchanged.'
        backup = self._restore(change)
        self._forget_edits(path)
        del self.changes[path]
        self.record('Rejected', f'{path}\nBackup: {backup}')
        return f'Restored pre-edit state. Backup: {backup}'

    def git_files(self):
        try:
            result = subprocess.run(['git', '--no-optional-locks', '-c', 'status.relativePaths=true', 'status',
                                     '--short', '-z', '--no-renames', '--untracked-files=normal', '--', '.'], cwd=self.root,
                                    capture_output=True, timeout=2)
            if result.returncode:
                return None
            return tuple(os.fsdecode(row) for row in result.stdout.split(b'\0') if row)
        except (OSError, subprocess.TimeoutExpired):
            return None

    def git_diff(self, path):
        from jebat_cli_new.git import _run_git
        args = ['--literal-pathspecs', 'diff', '--no-ext-diff', '--no-textconv', '--relative']
        blocks = []
        for flags in ([], ['--cached']):
            code, output, err = _run_git([*args, *flags, '--', path], cwd=str(self.root), timeout=3)
            if output or code:
                blocks.append(err if code else output)
        return '\n'.join(blocks) or 'Untracked or no textual diff.'

    def services(self):
        from jebat_cli_new import jobs
        return [safe_text(f'{job.id} · {job.command}')[:160] for job in list(jobs._JOBS.values())
                if job.proc and job.status() == 'running' and not job.command.startswith('swarm:')]

    def pulse(self):
        changes = 'Git unavailable' if self.git is None else f'{len(self.git)} Git changes'
        return (changes, f'{len(self.services())} active jobs · {len(self.diagnostics)} issues',
                self.tests[-1] if self.tests else 'No tests observed')
