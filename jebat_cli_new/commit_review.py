"""Interactive review for the current Git index. Never stage the working tree."""
from __future__ import annotations

import json
import os
import re
import shlex
import subprocess


class ReviewStopped(Exception):
    pass


def _git(*args, cwd=None):
    try:
        result = subprocess.run(['git', *args], cwd=cwd, capture_output=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ReviewStopped(str(exc)) from exc
    if result.returncode:
        raise ReviewStopped(result.stderr.decode(errors='replace').strip() or 'Cannot inspect staged changes.')
    return result.stdout


def staged(cwd=None):
    raw = _git('diff', '--cached', '--no-ext-diff', '--no-renames', '--raw', '--no-abbrev', '-z', cwd=cwd)
    if not raw:
        raise ReviewStopped('Nothing staged. Stage selected files with !git add -- <paths>, then /commit.')
    fields = raw.rstrip(b'\0').split(b'\0')
    names = []
    for meta, path in zip(fields[::2], fields[1::2]):
        status = meta.rsplit(b' ', 1)[-1].decode('ascii')
        if status == 'U':
            raise ReviewStopped('Resolve merge conflicts before committing.')
        names.append(f'{status}  {json.dumps(os.fsdecode(path))}')
    return raw, names


def review(screen, message, *, cwd=None, amend=False):
    original, names = staged(cwd)
    if not isinstance(message, str) or '\x00' in message:
        raise ReviewStopped('Use a text commit message.')
    title = 'Review staged changes' if not amend else 'Review staged changes · amend HEAD'
    if not message.strip():
        message = screen.edit_commit_message('')
    while message and message.strip():
        details = f'Message: {message}\n\nStaged files · {len(names)}\n' + '\n'.join(names)
        choice = screen.question(title, details, choices=(('no', 'Cancel'), ('yes', 'Commit'), ('edit', 'Edit message')))
        if choice == 'edit':
            message = screen.edit_commit_message(message)
            continue
        if choice != 'yes':
            break
        if staged(cwd)[0] != original:
            raise ReviewStopped('Staged files changed during review. Reopen /commit.')
        return message
    raise ReviewStopped('Commit cancelled. Staged files unchanged.')


def review_shell(screen, command, cwd=None):
    if not isinstance(command, str) or not re.search(r'(?:^|[;&|\n])\s*git\s+commit(?:\s|$)', command):
        return command, False
    # Do not evaluate a shell expression or include unstaged files in a reviewed commit.
    match = re.fullmatch(r'''\s*git\s+commit(?:\s+(?:-m|--message)\s+('(?:[^']*)'|"[^"`$\\]*"|[\w./:-]+))?\s*''', command)
    if not match:
        raise ReviewStopped('Use separate staging and /commit commands to review the exact files.')
    subject = shlex.split(match[1])[0] if match[1] else ''
    return shlex.join(['git', 'commit', '-m', review(screen, subject, cwd=cwd)]), True


def commit_staged(screen, message):
    from jebat_cli_new.git import commit
    from jebat_cli_new.tool_cards import record_work
    import time

    try:
        message = review(screen, message)
    except ReviewStopped as exc:
        return False, str(exc)
    start = time.monotonic()
    args = {'message': message}
    ok, output = screen.reader.run_command('git_commit', args, lambda: commit(message))
    record_work('git_commit', args, output, start, ok)
    return ok, output
