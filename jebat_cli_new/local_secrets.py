"""User-only local vault. Never register its contents as agent tools."""
from __future__ import annotations

import base64
import json
import os
import re

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from jebat_cli_new.workspace import atomic_file


_HEADER = b'JEBAT-v1\0'
_USAGE = 'Use /secret set <label>, /secret list, /secret show <label> or /secret delete <label>. Never type values into chat.'


def _unlock(blob, password):
    if blob is None:
        salt = os.urandom(16)
    else:
        if not blob.startswith(_HEADER):
            raise InvalidToken
        salt = blob[len(_HEADER):len(_HEADER) + 16]
    kdf = Scrypt(salt=salt, length=32, n=2**17, r=8, p=1)
    cipher = Fernet(base64.urlsafe_b64encode(kdf.derive(password.encode('utf-8'))))
    entries = {} if blob is None else json.loads(cipher.decrypt(blob[len(_HEADER) + 16:]))
    return salt, cipher, entries


def manage(home, command, screen):
    parts = command.split()
    if not parts:
        return _USAGE
    action = parts[0]
    label = parts[1] if len(parts) == 2 else ''
    if parts != ['list'] and not (action in ('set', 'delete', 'show') and re.fullmatch(r'[\w.-]{1,64}', label)):
        return _USAGE
    path = home / 'local-secrets.enc'
    try:
        if path.is_symlink():
            return 'Refusing a symlinked vault.'
        original = path.read_bytes() if path.exists() else None
        if original is None:
            if action != 'set':
                return 'No local secrets yet. Use /secret set <label>.'
            password = screen.masked_input('Create a vault passphrase', 'At least 12 characters. Lost passphrases cannot be recovered.')
            if len(password.strip()) < 12:
                return 'Use at least 12 characters. Nothing saved.'
            if screen.masked_input('Confirm your passphrase', 'Repeat the vault passphrase.') != password:
                return 'Passphrases did not match. Nothing saved.'
        else:
            password = screen.masked_input('Unlock local secrets', 'Enter your vault passphrase for this operation only.')
        salt, cipher, entries = _unlock(original, password)
        if action == 'list':
            return 'Local secrets: ' + (', '.join(sorted(entries)) or 'none')
        if action != 'set' and label not in entries:
            return 'No secret with that label.'
        if action == 'show':
            screen.reveal(entries[label])
            return 'Secret view closed.'
        if action == 'delete' or label in entries:
            verb = 'Delete' if action == 'delete' else 'Replace'
            if screen.question(f'{verb} {label}?', choices=(('no', 'Cancel'), ('yes', verb))) != 'yes':
                return 'Cancelled. Nothing changed.'
        if action == 'set':
            value = screen.masked_input(f'Value for {label}', 'Single line. Input is masked and not added to chat.')
            if not value or not value.isprintable():
                return 'Expected a nonempty, single-line value. Nothing saved.'
            entries[label] = value
        else:
            del entries[label]
        if (path.read_bytes() if path.exists() else None) != original:
            return 'Another session changed the vault. Retry this command.'
        atomic_file(path, _HEADER + salt + cipher.encrypt(json.dumps(entries).encode('utf-8')))
        return f'{label} deleted.' if action == 'delete' else f'{label} saved in your local vault.'
    except (KeyboardInterrupt, EOFError):
        return 'Cancelled. Nothing changed.'
    except (ValueError, InvalidToken):
        return 'Could not unlock the vault. Check the passphrase or vault file.'
    except OSError:
        return 'Could not access the local vault. Check your profile permissions.'
