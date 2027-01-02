"""Personal addressing preferences belong to the CLI profile, not the repository."""
from __future__ import annotations

import unicodedata


DEFINITION = {
    'name': 'preferred_name',
    'description': 'Read how to address the user. Set or clear only at their explicit request, with confirmation.',
    'parameters': {
        'type': 'object',
        'properties': {
            'action': {'type': 'string', 'enum': ['get', 'set', 'clear']},
            'name': {'type': 'string', 'maxLength': 48, 'description': 'Preferred name for set only'},
        },
        'required': ['action'],
        'additionalProperties': False,
    },
}


def _path():
    from jebat_cli_new.jebat import _JEBAT_HOME
    return _JEBAT_HOME / 'preferred-name'


def _validate(value):
    if not isinstance(value, str) or not value.isprintable():
        raise ValueError('Use a single line of text for your name.')
    name = ' '.join(value.split())
    if not 1 <= len(name) <= 48 or not any(ch.isalnum() for ch in name):
        raise ValueError('Use 1 to 48 characters, including a letter or number.')
    if not all(ch.isalnum() or ch in " ._-'’" or unicodedata.category(ch).startswith('M') for ch in name):
        raise ValueError('Use letters, numbers, spaces, apostrophes, periods, underscores or hyphens.')
    return name


def read_name():
    path = _path()
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size > 256:
            return ''
        return _validate(path.read_text(encoding='utf-8').removesuffix('\n'))
    except (OSError, ValueError):
        return ''


def preference(action, name=None, *, explicit=False):
    if action == 'get' and name is None:
        current = read_name()
        return f'Preferred name: {current}' if current else 'No preferred name set. Use /name <name>.'
    try:
        if action == 'set':
            name = _validate(name)
            question = f'Save “{name}” as your preferred name for this profile?'
        elif action == 'clear' and name is None:
            question = 'Forget your preferred name for this profile?'
        else:
            return 'Error: use get, set with a name, or clear.'
        if not explicit:
            from jebat_cli_new.safety import confirm_action
            if not confirm_action(question):
                return 'Cancelled. Preferred name unchanged.'
        if action == 'clear':
            _path().unlink(missing_ok=True)
            return 'Preferred name cleared. Your chat label is now You.'
        from jebat_cli_new.workspace import atomic_file
        atomic_file(_path(), name.encode('utf-8'))
        return f'I’ll call you {name}.'
    except (OSError, ValueError) as exc:
        return f'Error: {exc}'
